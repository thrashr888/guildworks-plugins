"""Stock CLI gateway + real Guildworks fixture server + scripted OpenAI-compatible model."""
import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import urllib.error
import urllib.request
from uuid import uuid4

TESTS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TESTS.parent))
import desktop_plugin.guildworks_wake as adapter


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def probe(url, data=None):
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=1) as reply:
            return reply.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return None


@contextlib.asynccontextmanager
async def process(*command, **kwargs):
    child = await asyncio.create_subprocess_exec(*command, **kwargs)
    try:
        yield child
    finally:
        if child.returncode is None:
            child.terminate()
        try:
            await asyncio.wait_for(child.wait(), 8)
        except TimeoutError:
            child.kill()
            await child.wait()


async def until(check, msg, timeout=35):
    async with asyncio.timeout(timeout):
        while not await check():
            await asyncio.sleep(.2)
    print(f'PASS {msg}', flush=True)


async def main(args):
    sys.path.insert(0, str(args.hermes_root))
    import hermes_bootstrap
    from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall, write_hermes_home
    from mcp.shared.auth import OAuthToken
    from tools.mcp.auth.storage import HermesTokenStorage
    import hermes_yaml as yaml

    os.umask(0o077)
    root = args.artifacts.resolve()
    root.mkdir(mode=0o700)
    home = root / 'hermes-home'
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR') if k in os.environ}
    env.update(HOME=str(root), HERMES_HOME=str(home), HERMES_DISABLE_LAZY_INSTALLS='1',
               HERMES_GATEWAY_LOCK_DIR=str(root / 'locks'), PYTHONUNBUFFERED='1',
               HERMES_STATE_DB_GUARD_BYPASS='1', AWS_EC2_METADATA_DISABLED='true')
    installed = root / 'installed'
    async with process('sh', str(TESTS.parent / 'install.sh'), str(installed), env=env) as installer:
        assert await asyncio.wait_for(installer.wait(), 5) == 0
    target = installed / 'guildworks-wake.py'
    script = [str(args.hermes_python), '-I', str(target), '--hermes-root', str(args.hermes_root),
              '--profile-home', str(home), '--fixture', '--seconds', '120']
    turns = []
    completed = []
    provider_errors = []

    def model(record):
        body = record['body']
        messages = body.get('messages', [])
        if not messages:
            return Text('Fixture auxiliary response.')
        last = messages[-1]
        if last['role'] == 'user' and adapter.PROMPT in str(last['content']):
            raw = str(last['content'])
            assert raw == adapter.PROMPT  # No text from the outbound SSE event enters this turn.
            tools = {t['function']['name'] for t in body.get('tools', [])}
            if not {'mcp__guildworks__gw_for_you', 'mcp__guildworks__gw_tasks_accept',
                    'mcp__guildworks__gw_tasks_complete'} <= tools:
                provider_errors.append('Stock Hermes did not expose required Guildworks tools')
                return Text('Fixture connector not available.')
            assert not any(t in tools for t in ('terminal', 'execute_code', 'web_extract'))
            turns.append(raw)
            return ToolCall('mcp__guildworks__gw_for_you', {'session': {'id': 'stock-fixture', 'role': 'main'}})
        if last['role'] == 'tool':
            history = [c for m in messages for c in (m.get('tool_calls') or [])]
            if not history:
                return Text('Fixture turn finished.')
            tool = history[-1]['function']
            name = tool['name']
            if name == 'mcp__guildworks__gw_for_you':
                # Hermes serializes MCP text results into the tool result.
                def tasks(node):
                    if isinstance(node, str):
                        try:
                            return tasks(json.loads(node))
                        except ValueError:
                            return []
                    if isinstance(node, list):
                        return [t for child in node for t in tasks(child)]
                    if isinstance(node, dict):
                        return node.get('tasks') or [t for child in node.values() for t in tasks(child)]
                    return []
                # The stock tool boundary wraps external content in an untrusted-data block.
                inbox = next((found for line in last['content'].splitlines() if (found := tasks(line))), [])
                if inbox:
                    task_id = inbox[0]['taskId']
                    return ToolCall('mcp__guildworks__gw_tasks_accept', {'claimId': 'stock-' + task_id, 'taskId': task_id})
            if name == 'mcp__guildworks__gw_tasks_accept':
                task_id = json.loads(tool['arguments'])['taskId']
                return ToolCall('mcp__guildworks__gw_tasks_complete', {'summary': 'Completed by stock Hermes wake fixture.',
                                                                   'taskId': task_id})
            if name == 'mcp__guildworks__gw_tasks_complete':
                completed.append(json.loads(tool['arguments'])['taskId'])
        return Text('Fixture turn finished.')

    async with process('node', '--no-warnings', str(TESTS / 'guildworks_fixture.mjs'),
                       str(args.guildworks_root), str(root / 'guildworks-state'), env=env,
                       stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE) as fixture:
        async def read():
            line = await asyncio.wait_for(fixture.stdout.readline(), 10)
            if not line:
                raise RuntimeError('Guildworks fixture did not reply')
            return json.loads(line)

        async def command(action, id=None):
            fixture.stdin.write(json.dumps({'action': action, 'id': id}).encode() + b'\n')
            await fixture.stdin.drain()
            return await read()

        ready = await read()  # Private pipe, including synthetic OAuth grant: never print it.
        gw_port = port()
        listener = f'http://127.0.0.1:{gw_port}'
        with FakeLLMServer(model) as fake:
            write_hermes_home(home, fake.base_url)
            cfg_path = home / 'config.yaml'
            cfg = yaml.safe_load(cfg_path.read_text())
            cfg.update(yaml.safe_load((installed / 'config.example.yaml').read_text()))
            cfg['mcp_servers']['guildworks'].update(url=ready['url'], headers={'Host': ready['host']})
            cfg['guildworks_wake']['agent_id'] = ready['receiver']
            extra = cfg['platforms']['webhook']['extra']
            extra['port'] = gw_port
            extra['routes'][adapter.ROUTE]['secret'] = uuid4().hex + uuid4().hex
            cfg.update(skills={'auto_update': False}, memory={'memory_enabled': False, 'user_profile_enabled': False})
            cfg_path.write_text(json.dumps(cfg))
            await HermesTokenStorage('guildworks', hermes_home=home, server_url=ready['url']).set_tokens(
                OAuthToken.model_validate(ready['token']))
            # Same unmodified stock CLI entry point under its installed dependency Python,
            # but without the package-manager launcher needing the real user's HOME.
            launch = [str(args.hermes_python), '-I', '-c',
                      'import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); '
                      'import hermes_bootstrap; runpy.run_module("hermes_cli.main", run_name="__main__")',
                      str(args.hermes_root), 'gateway', 'run']
            print('Fixture OAuth grant was seeded through stock HermesTokenStorage.', flush=True)
            with (root / 'stock-gateway.log').open('wb') as glog, (root / 'wake-adapter.log').open('wb') as alog:
                async with process(*launch, env=env, cwd=root, stdout=glog, stderr=asyncio.subprocess.STDOUT) as gateway:
                    async def healthy():
                        assert gateway.returncode is None, f'stock gateway exited: {gateway.returncode}'
                        return probe(listener + '/health') == 200
                    await until(healthy, 'unmodified gateway listening on loopback')
                    assert probe(listener + '/webhooks/' + adapter.ROUTE, b'{"event_type":"guildworks-wake"}') == 404
                    assert not turns
                    print('PASS unsigned local POST rejected; no model turn', flush=True)
                    cfg['guildworks_wake']['agent_id'] = ready['sender']
                    cfg_path.write_text(json.dumps(cfg))
                    async with process(*script, env=env, cwd=root, stdout=asyncio.subprocess.PIPE) as wrong:
                        refusal, _ = await asyncio.wait_for(wrong.communicate(), 10)
                        assert wrong.returncode == 1 and b'refused the pinned agent' in refusal
                    assert await command('streams') == [] and not turns
                    cfg['guildworks_wake']['agent_id'] = ready['receiver']
                    cfg_path.write_text(json.dumps(cfg))
                    print('PASS same valid OAuth grant could not stream another agent ID; no wake', flush=True)
                    async with process(*script, env=env, cwd=root, stdout=alog, stderr=asyncio.subprocess.STDOUT) as sidecar:
                        async def bootstrap():
                            assert sidecar.returncode is None, f'wake adapter exited: {sidecar.returncode}'
                            assert not provider_errors, provider_errors
                            return await command('inbox-calls') == 1
                        await until(bootstrap, 'startup reconciliation called real gw_for_you via stock MCP')
                        assert len(turns) == 1
                        agent_log = home / 'logs' / 'agent.log'
                        async def settled():
                            return '[webhook] Response for webhook:' in agent_log.read_text()
                        await until(settled, 'startup webhook run finished before submitting new work')
                        await command('other')
                        fresh = await command('submit', 'while-idle')
                        async def finished(task):
                            assert sidecar.returncode is None, f'wake adapter exited: {sidecar.returncode}'
                            row = await command('get', task['taskId'])
                            return row['state'] == 'complete' and 'Completed by stock Hermes wake fixture.' in json.dumps(row)
                        await until(lambda: finished(fresh), 'idle stream woke stock Hermes; sender observed task completion')
                        assert len(turns) == 2 and await command('inbox-calls') == 2
                        assert await command('streams') == [None]
                        gap = await command('disconnect', 'while-disconnected')
                        await until(lambda: finished(gap), 'reconnect reconciled inbox and completed task created during disconnect')
                        streams = await command('streams')
                        assert len(streams) >= 2 and isinstance(streams[1], str)
                        assert fresh['taskId'] in completed and gap['taskId'] in completed
                        lines = agent_log.read_text().splitlines()
                        sessions = [match[1] for line in lines if 'platform=webhook history=0' in line
                                    if (match := re.search(r'conversation turn: session=(\S+)', line))]
                        assert len(set(sessions)) == 3
                        print('PASS separate fresh webhook sessions:', ', '.join(sessions), flush=True)
                        print('PASS cursor replay and no extra wakes from other-agent/cross-tenant hints', flush=True)
                        sidecar.terminate()
                        assert await asyncio.wait_for(sidecar.wait(), 5) == 0
                        print('PASS adapter stopped cleanly on SIGTERM', flush=True)
                    secrets = [ready['token']['access_token'], extra['routes'][adapter.ROUTE]['secret']]
                    if refresh := ready['token'].get('refresh_token'):
                        secrets.append(refresh)
                    logs = [*root.glob('*.log'), *(home / 'logs').glob('*.log')]
                    for logfile in logs:
                        assert not any(secret in logfile.read_text() for secret in secrets), f'Secret in {logfile.name}'
                    (root / 'receipt.json').write_text(json.dumps({'webhook_session_ids': sessions,
                         'sender_observed_completed': [fresh['taskId'], gap['taskId']], 'logs_scanned': len(logs)}, indent=2))
            await asyncio.wait_for(fixture.communicate(b'{"action":"quit"}\n'), 8)
        # Secret-bearing fixture state is not an evidence artifact.
        for name in ('hermes-home', 'guildworks-state'):
            shutil.rmtree(root / name)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('hermes-root', 'hermes-python', 'guildworks-root', 'artifacts'):
        cli.add_argument('--' + arg, required=True, type=Path)
    asyncio.run(main(cli.parse_args()))
