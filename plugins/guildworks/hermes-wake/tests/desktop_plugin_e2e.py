"""Run with stock Hermes's installed Python. Synthetic home, model and GUI client only."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Installed launcher can re-exec with runpy.
from stock_e2e import process, until


PLUGIN = 'guildworks-desktop-wake-fixture'
WARM = 'Before the wake: synthetic Desktop conversation.'
WAKE = 'Guildworks inbox check requested by the approved wake integration.'
REPLY = 'Synthetic unattended inbox reply.'
PAYLOAD = 'UNTRUSTED_FIXTURE_PAYLOAD_MUST_NOT_ENTER_PROMPT'


async def main(args):
    stock = args.hermes_root.resolve()
    sys.path.insert(0, str(stock))
    import hermes_bootstrap  # noqa: F401
    import hermes_yaml as yaml
    from gateway.session import Platform, SessionSource, build_session_key
    from tests.fakes.fake_llm_provider import FakeLLMServer, Text, write_hermes_home
    from websockets.asyncio.client import connect
    from websockets.typing import Subprotocol

    def control(home, verb, params=None):
        pointer = home / 'gateway.sock.path'
        path = pointer.read_text().strip() if pointer.exists() else str(home / 'gateway.sock')
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(2)
            peer.connect(path)
            peer.sendall(json.dumps(dict(protocol=1, verb=verb, id=1, params=params or {})).encode() + b'\n')
            with peer.makefile('rb') as stream:
                result = json.loads(stream.readline())
        assert result['ok'], result
        return result['result']

    def websocket(home, desc):
        grant = control(home, 'session-ticket', dict(profile_id=str(home), instance_id=desc['instance_id'],
                                                     purpose='interactive'))
        return connect(desc['api_origin'].replace('http:', 'ws:') + '/api/ws', max_queue=None,
                       subprotocols=[Subprotocol('hermes-gateway-v1'),
                                     Subprotocol('hermes-gateway-ticket.' + grant['ticket'])])

    async def rpc(ws, method, **params):
        await ws.send(json.dumps(dict(jsonrpc='2.0', id=method, method=method, params=params)))
        async with asyncio.timeout(20):
            while True:
                reply = json.loads(await ws.recv())
                if reply.get('id') == method:
                    assert 'result' in reply, reply
                    return reply

    # Keep the actual venv symlink path, not its base interpreter target.
    launch = [str(args.hermes_python.absolute()), '-I', '-c',
              'import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); '
              'import hermes_bootstrap; runpy.run_module("hermes_cli.main",run_name="__main__")', str(stock)]
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR') if k in os.environ}
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=args.scratch) as folder:
        root = Path(folder).resolve()
        home = root / 'home'
        env.update(HOME=str(root), HERMES_HOME=str(home), USERPROFILE=str(root),
                   GUILDWORKS_DESKTOP_FIXTURE_DIR=str(root), HERMES_DISABLE_LAZY_INSTALLS='1',
                   HERMES_GATEWAY_LOCK_DIR=str(root / 'locks'), PYTHONUNBUFFERED='1',
                   AWS_EC2_METADATA_DISABLED='true')
        calls = []

        def model(record):
            messages = record['body'].get('messages', [])
            last = messages[-1]['content'] if messages else None
            if last in (WARM, WAKE):
                calls.append((last, messages))
            return Text(REPLY if last == WAKE else 'Synthetic Desktop history reply.')

        # With all tools disabled, the fake class routes these requests through its aux responder.
        with FakeLLMServer(model, aux=model) as fake:
            write_hermes_home(home, fake.base_url)
            # A fresh cache prevents a foreground lookup against the public registry.
            (home / 'models_dev_cache.json').write_text(json.dumps({'fixture-offline': {
                'id': 'fixture-offline', 'env': [], 'models': {}}}))
            config = home / 'config.yaml'
            cfg = yaml.safe_load(config.read_text())
            cfg.update(gateway={'multiplex_profiles': False}, skills={'auto_update': False},
                       auxiliary={'title_generation': {'enabled': False}},
                       memory={'memory_enabled': False, 'user_profile_enabled': False},
                       plugins={'entries': {PLUGIN: {'allow_gateway_injection': False}}})
            config.write_text(json.dumps(cfg))
            pl = home / 'plugins' / PLUGIN
            pl.mkdir(parents=True)
            (pl / 'plugin.yaml').write_text(f'name: {PLUGIN}\nversion: 0.0.1\ndescription: Synthetic wake fixture\n')
            shutil.copyfile(Path(__file__).with_name('desktop_wake_plugin.py'), pl / '__init__.py')
            log = root / 'gateway.log'
            with log.open('wb') as output:
                try:
                    async with process(*launch, 'gateway', 'run', env=env, cwd=root,
                                       stdout=output, stderr=asyncio.subprocess.STDOUT) as gateway:
                        async def ready():
                            assert gateway.returncode is None, gateway.returncode
                            try:
                                return control(home, 'identify').get('state') == 'ready'
                            except (OSError, ValueError):
                                return False

                        await until(ready, 'isolated stock gateway booted')
                        desc = control(home, 'identify')
                        assert desc['api_origin'].startswith('http://127.0.0.1:'), desc['api_origin']

                        def rows():
                            with sqlite3.connect(f'file:{home / "state.db"}?mode=ro', uri=True) as db:
                                return db.execute('SELECT target_session_id, request_id, status, principal_id '
                                                  'FROM session_admissions').fetchall()

                        async def warmed():
                            return any(req == 'warm' and status == 'terminal' for _, req, status, _ in rows())

                        async with websocket(home, desc) as ws:
                            fresh = (await rpc(ws, 'session.create', request_id='gui-fixture', source='gui',
                                               cwd=str(root), toolsets=[]))['result']
                            sid = fresh['session_id']
                            assert fresh['info']['source'] == 'gui' and sid == fresh['stored_session_id']
                            assert (await rpc(ws, 'prompt.submit', session_id=sid, input_id='warm', text=WARM,
                                              surface='desktop'))['result']['status'] == 'queued'
                            await until(warmed, 'GUI session has completed its first turn')
                        route = build_session_key(SessionSource(platform=Platform.LOCAL, chat_id=sid, chat_type='dm'))
                        (root / 'approved-route').write_text(route)
                        receipts = root / 'plugin-receipts.jsonl'
                        assert not receipts.exists()

                        async def cli(action):
                            async with process(*launch, 'plugins', action, PLUGIN, env=env, cwd=root,
                                               stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT) as child:
                                stdout, _ = await asyncio.wait_for(child.communicate(), 45)
                                assert child.returncode == 0, stdout.decode()

                        def receipts_for(step):
                            if not receipts.exists():
                                return []
                            return [row for line in receipts.read_text().splitlines() if line.endswith('}')
                                    and (row := json.loads(line))['pid'] == gateway.pid and row['step'] == step]

                        async def plugin_loaded():
                            return receipts_for('load')

                        await cli('enable')
                        await until(plugin_loaded, 'stock CLI enable registered the plugin in the live owner PID')

                        async def trigger(number):
                            temp = root / 'pending'
                            temp.write_text(PAYLOAD)
                            temp.replace(root / 'synthetic-event')

                            async def seen():
                                return len(receipts_for('event')) == number

                            await until(seen, f'plugin received synthetic event {number}')
                            return receipts_for('event')[-1]

                        assert (await trigger(1))['accepted'] is False
                        assert not any(req.startswith('["plugin",') for _, req, _, _ in rows()), rows()
                        assert [text for text, _ in calls] == [WARM], ([text for text, _ in calls], rows(),
                                                                      [r['body'].get('messages', [])[-1:]
                                                                       for r in fake.requests])
                        print('PASS injection denied without explicit plugin grant', flush=True)
                        cfg = yaml.safe_load(config.read_text())
                        cfg['plugins']['entries'][PLUGIN]['allow_gateway_injection'] = True
                        config.write_text(json.dumps(cfg))
                        wake = await trigger(2)
                        assert wake['accepted'] is True and wake['clients'] == 0, wake

                        def plugin_rows():
                            return [r for r in rows() if r[1].startswith('["plugin",')]

                        async def settled():
                            return any(r[2] == 'terminal' for r in plugin_rows())

                        # Do not reconnect any viewer until the stock FIFO settles the wake.
                        await until(settled, 'plugin FIFO admission settled with no Desktop viewer connected')
                        row, = plugin_rows()
                        assert row[0] == sid and row[3] == 'automation:' + route, row
                        assert [text for text, _ in calls] == [WARM, WAKE]
                        assert any(m['content'] == WARM for m in calls[-1][1]), calls[-1]
                        assert all(PAYLOAD not in json.dumps(r['body']) for r in fake.requests)
                        async with websocket(home, desc) as ws:
                            replay = (await rpc(ws, 'session.resume', session_id=sid))['result']
                            assert replay['stored_session_id'] == sid
                            transcript = [(m['role'], m.get('content')) for m in replay['messages']]
                            assert ('user', WARM) in transcript and ('user', WAKE) in transcript, transcript
                            assert ('assistant', REPLY) in transcript, transcript
                            assert PAYLOAD not in json.dumps(transcript)
                        print(f'PASS real model turn and reply replayed in the same GUI chat {sid}', flush=True)

                        await cli('disable')

                        async def stopped():
                            return any(r['stopped'] for r in receipts_for('unload'))

                        await until(stopped, 'stock CLI disable called on_unload and stopped the listener')
                        assert control(home, 'identify')['instance_id'] == desc['instance_id']
                except Exception:
                    print(log.read_text(), file=sys.stderr)
                    raise


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('hermes-root', 'hermes-python', 'scratch'):
        cli.add_argument(f'--{name}', type=Path, required=True)
    asyncio.run(main(cli.parse_args()))
