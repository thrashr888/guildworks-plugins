"""Synthetic-only Python plugin. The local marker stands in for a validated event."""
import json
import os
from pathlib import Path
import threading


PROMPT = 'Guildworks inbox check requested by the approved wake integration.'


def register(ctx):
    location = os.environ.get('GUILDWORKS_DESKTOP_FIXTURE_DIR')
    if not location:
        return
    fixture = Path(location)
    session_key = (fixture / 'approved-route').read_text().strip()
    stop = threading.Event()

    def record(name, **fields):
        with (fixture / 'plugin-receipts.jsonl').open('a', encoding='utf-8') as out:
            out.write(json.dumps(dict(step=name, pid=os.getpid(), **fields)) + '\n')

    def listen():
        trigger = fixture / 'synthetic-event'
        while not stop.wait(.05):
            try:
                trigger.unlink()  # Signal only. Never read event bytes, text or routing data.
            except FileNotFoundError:
                continue
            clients = len(ctx.active_clients())
            accepted = ctx.inject_message(PROMPT, session_key=session_key)
            record('event', clients=clients, accepted=accepted)

    thread = threading.Thread(target=listen, name='guildworks-fixture-listener', daemon=True)

    def unload():
        stop.set()
        thread.join(timeout=2)
        record('unload', stopped=not thread.is_alive())

    ctx.on_unload(unload)
    record('load')
    thread.start()
