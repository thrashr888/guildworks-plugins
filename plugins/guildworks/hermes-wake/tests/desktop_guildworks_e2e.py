"""Real Guildworks HTTP + stock Hermes multiplexer + fake model + native Desktop WebSocket."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from stock_e2e import TESTS, adapter, process, until

PLUGIN = 'guildworks-desktop-wake'
WARM = 'Synthetic Desktop history in the approved profile.'
OUTSIDE = 'Synthetic Desktop history in the other profile.'
REPLY = 'Synthetic Desktop inbox reply.'
SUMMARY = 'Completed by the Desktop wake fixture.'


def control(home, verb, params=None):
    pointer = home / 'gateway.sock.path'
    path = pointer.read_text().strip() if pointer.exists() else str(home / 'gateway.sock')
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(12)
        peer.connect(path)
        peer.sendall(json.dumps(dict(protocol=1, verb=verb, id=1, params=params or {})).encode() + b'\n')
        with peer.makefile('rb') as stream:
            response = json.loads(stream.readline())
    assert response['ok'], response
    return response['result']


async def rpc(ws, method, **params):
    await ws.send(json.dumps(dict(jsonrpc='2.0', id=method, method=method, params=params)))
    async with asyncio.timeout(25):
        while True:
            reply = json.loads(await ws.recv())
            if reply.get('id') == method:
                assert 'result' in reply, reply
                return reply['result']


def rows(home):
    with sqlite3.connect((home / 'state.db').as_uri() + '?mode=ro', uri=True) as db:
        return db.execute('SELECT target_session_id, request_id, status, principal_id FROM session_admissions').fetchall()


def admissions(home):
    return [row for row in rows(home) if row[1].startswith('["plugin",')]


def first_tasks(value):
    if isinstance(value, str):
        try:
            return first_tasks(json.loads(value))
        except ValueError:
            return []
    if isinstance(value, dict):
        return value.get('tasks') or first_tasks(list(value.values()))
    if isinstance(value, list):
        return next((found for child in value if (found := first_tasks(child))), [])
    return []


async def main(args):
    stock = args.hermes_root.resolve()
    sys.path.insert(0, str(stock))
    # The fixture driver uses the supplied dependency venv without booting against the live HOME.
    import hermes_yaml as yaml
    from mcp.shared.auth import OAuthToken
    from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall, write_hermes_home
    from tools.mcp.auth.storage import HermesTokenStorage
    from websockets.asyncio.client import connect
    from websockets.typing import Subprotocol

    launch = [str(args.hermes_python.absolute()), '-I', '-c',
              'import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); '
              'import hermes_bootstrap; runpy.run_module("hermes_cli.main",run_name="__main__")', str(stock)]
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR') if k in os.environ}
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=args.scratch) as folder:
        root = Path(folder).resolve()
        home = root / 'home'
        target = home / 'profiles' / 'inbox'
        env.update(HOME=str(root), HERMES_HOME=str(home), USERPROFILE=str(root),
                   HERMES_DISABLE_LAZY_INSTALLS='1', HERMES_GATEWAY_LOCK_DIR=str(root / 'locks'),
                   PYTHONUNBUFFERED='1', AWS_EC2_METADATA_DISABLED='true', GUILDWORKS_DESKTOP_WAKE_FIXTURE='1')
        async with process('node', '--no-warnings', str(TESTS / 'guildworks_fixture.mjs'),
                           str(args.guildworks_root.resolve()), str(root / 'gw-state'), '/mcp/hermes', env=env,
                           stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE) as fixture:
            async def read():
                line = await asyncio.wait_for(fixture.stdout.readline(), 10)
                assert line, 'Guildworks fixture closed its control pipe'
                return json.loads(line)

            async def command(action, ident=None):
                fixture.stdin.write(json.dumps(dict(action=action, id=ident)).encode() + b'\n')
                await fixture.stdin.drain()
                return await read()

            ready = await read()  # Private pipe: never print the grants.
            assert ready['url'].startswith('http://127.0.0.1:') and ready['url'].endswith('/mcp/hermes')
            secrets = [token[key] for token in (ready['token'], ready['senderToken'])
                       for key in ('access_token', 'refresh_token') if token.get(key)]
            event_uri = f"guildworks://agent/{ready['receiver']}/tasks"
            wakes, completed, bad = [], [], []

            def model(record):
                body = record['body']
                messages = body.get('messages', [])
                last = messages[-1] if messages else {}
                if last.get('role') == 'user' and last.get('content') == adapter.PROMPT:
                    exposed = {t['function']['name'] for t in body.get('tools', []) if t['type'] == 'function'}
                    required = {'gw_for_you', 'gw_tasks_accept', 'gw_tasks_complete'}
                    if ({f'mcp__guildworks__{name}' for name in required} - exposed or 'terminal' in exposed
                            or not any(m.get('content') == WARM for m in messages)
                            or any(m.get('content') == OUTSIDE for m in messages)
                            or event_uri in json.dumps(messages)):
                        bad.append('Wrong tools, history or event URI in the wake model input')
                        return Text('Fixture assertion failed.')
                    wakes.append(messages)
                    return ToolCall('mcp__guildworks__gw_for_you', {'session': {'id': 'desktop-fixture', 'role': 'main'}})
                if last.get('role') == 'tool':
                    history = [c['function'] for m in messages for c in m.get('tool_calls', [])]
                    if history:
                        call = history[-1]
                        if call['name'].endswith('__gw_for_you'):
                            tasks = next((x for line in last['content'].splitlines() if (x := first_tasks(line))), [])
                            if tasks:
                                tid = tasks[0]['taskId']
                                return ToolCall('mcp__guildworks__gw_tasks_accept', {'claimId': 'desktop-' + tid, 'taskId': tid})
                        if call['name'].endswith('__gw_tasks_accept'):
                            tid = json.loads(call['arguments'])['taskId']
                            return ToolCall('mcp__guildworks__gw_tasks_complete', {'taskId': tid, 'summary': SUMMARY})
                        if call['name'].endswith('__gw_tasks_complete'):
                            completed.append(json.loads(call['arguments'])['taskId'])
                    return Text(REPLY)
                return Text('Synthetic prior reply.')

            with FakeLLMServer(model, aux=model) as fake:
                for profile in (home, target):
                    write_hermes_home(profile, fake.base_url)
                    # Suppress external registry and auxiliary traffic in the isolated gateway.
                    (profile / 'models_dev_cache.json').write_text(json.dumps({'fixture-offline': {
                        'id': 'fixture-offline', 'env': [], 'models': {}}}))
                    config = profile / 'config.yaml'
                    cfg = yaml.safe_load(config.read_text())
                    cfg.update(gateway={'multiplex_profiles': True}, skills={'auto_update': False},
                               auxiliary={'title_generation': {'enabled': False}},
                               memory={'memory_enabled': False, 'user_profile_enabled': False},
                               tools={'tool_search': {'enabled': 'off'}, 'connectors': {'enabled': False}})
                    config.write_text(json.dumps(cfg))
                cfg_path = target / 'config.yaml'
                cfg['mcp_servers'] = {'guildworks': {'url': ready['url'], 'auth': 'oauth',
                                                    'headers': {'Host': ready['host']}}}
                cfg['plugins'] = {'entries': {PLUGIN: {'allow_gateway_injection': False}}}
                cfg_path.write_text(json.dumps(cfg))
                storage = HermesTokenStorage('guildworks', hermes_home=target, server_url=ready['url'])

                async def grant(name):
                    await storage.set_tokens(OAuthToken.model_validate(ready[name]))

                await grant('token')
                assert await storage.get_tokens() is not None
                shared_url = ready['url'].removesuffix('/hermes')
                assert await HermesTokenStorage('guildworks', hermes_home=target, server_url=shared_url).get_tokens() is None
                # The other home holds a different grant for the same connector and endpoint.
                await HermesTokenStorage('guildworks', hermes_home=home, server_url=ready['url']).set_tokens(
                    OAuthToken.model_validate(ready['senderToken']))
                async with process('sh', str(TESTS.parent / 'install-desktop.sh'), str(target), cwd=root,
                                   env=env) as installer:
                    assert await asyncio.wait_for(installer.wait(), 10) == 0

                log = root / 'gateway.log'
                with log.open('wb') as output:
                    try:
                        async with process(*launch, 'gateway', 'run', env=env, cwd=root,
                                           stdout=output, stderr=asyncio.subprocess.STDOUT) as gateway:
                            async def ready_owner():
                                assert gateway.returncode is None, gateway.returncode
                                try:
                                    return control(home, 'identify').get('state') == 'ready'
                                except (OSError, ValueError):
                                    return False

                            await until(ready_owner, 'stock gateway ready with disposable HOME')
                            desc = control(home, 'identify')
                            assert desc['api_origin'].startswith('http://127.0.0.1:'), desc
                            assert {p['profile_id'] for p in desc['served_profiles']} >= {str(home), str(target)}

                            def websocket(profile):
                                ticket = control(home, 'session-ticket', dict(profile_id=str(profile),
                                                 instance_id=desc['instance_id'], purpose='interactive'))['ticket']
                                return connect(desc['api_origin'].replace('http:', 'ws:') + '/api/ws',
                                               subprotocols=[Subprotocol('hermes-gateway-v1'),
                                                             Subprotocol('hermes-gateway-ticket.' + ticket)])

                            async def create(profile, text, toolsets):
                                async with websocket(profile) as ws:
                                    first = await rpc(ws, 'session.create', request_id='gui-fixture', source='gui',
                                                      cwd=str(root), toolsets=toolsets)
                                    sid = first['session_id']
                                    assert first['info']['source'] == 'gui' and sid == first['stored_session_id']
                                    queued = await rpc(ws, 'prompt.submit', session_id=sid, input_id='warm',
                                                       text=text, surface='desktop')
                                    assert queued['status'] == 'queued'

                                    async def warmed():
                                        return any(r[0] == sid and r[1:3] == ('warm', 'terminal') for r in rows(profile))

                                    await until(warmed, f'{profile.name} Desktop history committed')
                                    return sid

                            wrong_sid = await create(home, OUTSIDE, [])
                            sid = await create(target, WARM, ['mcp-guildworks'])
                            assert not await command('stream-attempts') and not wakes

                            def update(**changes):
                                loaded = yaml.safe_load(cfg_path.read_text())
                                loaded['plugins']['entries'][PLUGIN].update(changes)
                                cfg_path.write_text(json.dumps(loaded))

                            async def cli(action):
                                if args.offline_reload:
                                    # Exercise the same stock reload verb without asking the CLI
                                    # package manager to resolve/install into the disposable home.
                                    loaded = yaml.safe_load(cfg_path.read_text())
                                    enabled = action == 'enable'
                                    loaded['plugins'].update(enabled=[PLUGIN] if enabled else [],
                                                             disabled=[] if enabled else [PLUGIN])
                                    cfg_path.write_text(json.dumps(loaded))
                                    reply = control(home, 'reload-plugins', {'home': str(target)})
                                    active = any(item['key'] == PLUGIN for item in reply['activations'])
                                    assert reply['reloaded'] and active == enabled, reply
                                    return
                                async with process(*launch, '-p', 'inbox', 'plugins', action, PLUGIN,
                                                   env=env, cwd=root, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.STDOUT) as child:
                                    data, _ = await asyncio.wait_for(child.communicate(), 45)
                                    assert child.returncode == 0, data.decode()

                            async def log_contains(text):
                                return any(text in p.read_text() for p in (log, *target.glob('logs/*.log')))

                            await cli('enable')
                            await until(lambda: log_contains('explicit enable and allow_gateway_injection: true'),
                                        'missing injection grant explicitly rejected')
                            assert not await command('stream-attempts') and not admissions(target)
                            async with websocket(target) as ws:
                                await rpc(ws, 'session.resume', session_id=sid)
                                answer = await rpc(ws, 'slash.exec', session_id=sid, command='/guildworks-wake-route')
                                route = answer['output'].split('Desktop session key: ', 1)[1].strip()
                                assert f'Profile home: {target}' in answer['output'], answer
                                assert route == f'agent:inbox:local:dm:{sid}', answer
                            print('PASS read-only slash command reported exact live Desktop route with injection off', flush=True)
                            await cli('disable')

                            update(allow_gateway_injection=True, session_key=route, agent_id=ready['receiver'])
                            await command('redirect-on')
                            await cli('enable')
                            await until(lambda: log_contains('Guildworks refused the request'), 'MCP redirect refused')
                            await cli('disable')
                            assert await command('redirect-off') == {'redirects': 1, 'redirectTargetHits': 0}
                            assert not await command('stream-attempts') and not admissions(target)

                            update(agent_id=ready['sender'])
                            await cli('enable')

                            async def denied_agent():
                                return {'actor': 'receiver', 'agent': ready['sender'], 'opened': False, 'cursor': None} in (
                                    await command('stream-attempts'))

                            await until(denied_agent, 'valid receiver bearer cannot subscribe to another Guildworks agent')
                            assert not await command('streams') and not wakes
                            await cli('disable')

                            update(session_key=f'agent:main:local:dm:{wrong_sid}', agent_id=ready['receiver'])
                            await cli('enable')
                            await until(lambda: log_contains('pinned target is not a live Desktop chat of this profile'),
                                        'exact live chat of another served profile refused')
                            assert not admissions(target) and not admissions(home) and not wakes
                            await cli('disable')

                            update(session_key=route)
                            await cli('enable')

                            async def settled(count):
                                assert not bad, bad
                                items = admissions(target)
                                assert len(items) <= count and not admissions(home), items
                                return len(items) == count and all(r[2] == 'terminal' for r in items)

                            await until(lambda: settled(1), 'hot enable performed initial inbox reconciliation without a viewer')
                            assert len(wakes) == await command('inbox-calls') == 1
                            await command('other')
                            await asyncio.sleep(adapter.CADENCE + .5)
                            assert len(wakes) == 1 and await settled(1)
                            print('PASS other-agent and cross-tenant updates caused no extra wake', flush=True)

                            async def finished(task):
                                row = await command('get', task['taskId'])
                                return row['state'] == 'complete' and SUMMARY in json.dumps(row)

                            fresh = await command('submit', 'idle')
                            await until(lambda: finished(fresh), 'idle push ran real MCP tools; sender read back task result')
                            await until(lambda: settled(2), 'idle wake settled in the stock Desktop FIFO')
                            gap = await command('disconnect', 'disconnected')
                            await until(lambda: finished(gap), 'task created with zero streams completed after reconnect')
                            await until(lambda: settled(3), 'reconnect wake settled without opening a viewer')
                            assert [fresh['taskId'], gap['taskId']] == completed
                            assert len(wakes) == await command('inbox-calls') == 3
                            assert set(await command('streams')) == {None} and len(await command('streams')) >= 3
                            assert all(r[0] == sid and r[3] == 'automation:' + route for r in admissions(target))
                            async with websocket(target) as ws:
                                replay = await rpc(ws, 'session.resume', session_id=sid)
                                assert replay['stored_session_id'] == sid
                                transcript = [(m['role'], m.get('content')) for m in replay['messages']]
                                assert ('user', WARM) in transcript and ('user', adapter.PROMPT) in transcript
                                assert ('assistant', REPLY) in transcript and event_uri not in json.dumps(transcript)
                            print('PASS prior history and fixed wake reply replayed in the same Desktop chat', flush=True)

                            # Replace the correct grant while the existing response is active. The old
                            # response can still deliver server-side hints, but must no longer schedule.
                            await grant('senderToken')
                            replaced = await command('submit', 'replaced-token')

                            async def denied_replacement():
                                return await command('replacement-refusals') > 0

                            await until(denied_replacement, 'replacement grant re-negotiated and the named route refused it')
                            assert not any(row['actor'] == 'sender' for row in await command('stream-attempts'))
                            assert len(wakes) == 3 and not await finished(replaced)
                            await cli('disable')
                            await grant('token')
                            await cli('enable')
                            await until(lambda: finished(replaced), 'reauthorized same agent reconciled pending work after hot enable')
                            await until(lambda: settled(4), 'reauthorized reconciliation settled')
                            assert await command('streams-open') == 1
                            await cli('disable')

                            async def closed():
                                return await command('streams-open') == 0

                            await until(closed, 'hot disable closed the actual server stream')
                            disabled = await command('submit', 'disabled')
                            await asyncio.sleep(adapter.CADENCE + .5)
                            assert not await finished(disabled) and len(wakes) == 4 and await settled(4)
                            assert control(home, 'identify')['instance_id'] == desc['instance_id']
                            print('PASS no stream, admission or wake after disable in the same gateway instance', flush=True)
                    except Exception:
                        # Never echo even fixture credential material in diagnostics.
                        diagnostic = log.read_text()
                        for secret in secrets:
                            diagnostic = diagnostic.replace(secret, '[fixture credential]')
                        print(diagnostic, file=sys.stderr)
                        raise
                for logfile in (log, *home.glob('logs/*.log'), *target.glob('logs/*.log')):
                    assert not any(secret in logfile.read_text() for secret in secrets), logfile.name
            await asyncio.wait_for(fixture.communicate(b'{"action":"quit"}\n'), 10)
            assert fixture.returncode == 0


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('hermes-root', 'hermes-python', 'guildworks-root', 'scratch'):
        cli.add_argument(f'--{key}', type=Path, required=True)
    cli.add_argument('--offline-reload', action='store_true',
                     help='Reload the disposable profile through the stock control socket without CLI package admission')
    asyncio.run(main(cli.parse_args()))
