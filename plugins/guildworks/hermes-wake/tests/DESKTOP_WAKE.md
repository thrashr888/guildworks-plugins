# Stock Desktop wake fixture

**Result:** On unmodified Hermes `364f6582025d4c9c85690e1030924699f175b02d`, a Python plugin loaded by the canonical gateway can start an unattended turn in an existing idle, gateway-owned Desktop chat. This is separate from #9's signed webhook, which starts a fresh session. The fixture does not install a production integration.

Run from this worktree (macOS/POSIX):

```sh
PYTHONDONTWRITEBYTECODE=1 ~/.hermes/hermes-agent/venv/bin/python \
  plugins/guildworks/hermes-wake/tests/desktop_plugin_e2e.py \
  --hermes-root ~/.hermes/hermes-agent \
  --hermes-python ~/.hermes/hermes-agent/venv/bin/python \
  --scratch ~/.hermes/cache/scratch
```

The fixture starts the stock CLI gateway under a disposable HOME with a loopback fake model. It creates a `source=gui` session using the same authenticated canonical WebSocket protocol as Desktop, warms the chat and waits for settlement, then disconnects the only viewer. Stock `hermes plugins enable` loads the fixture plugin into the already-running gateway; lack of `plugins.entries.<id>.allow_gateway_injection: true` denies the first attempt. With the synthetic grant enabled, a local marker wakes exactly one turn. The marker's contents are never read. The harness checks an `automation:<route>` admission settled in the same session before reconnecting, the fake model received the fixed message plus prior history, and replay contains the new reply. `hermes plugins disable` invokes `ctx.on_unload` in the same gateway instance and stops the listener. The temporary HOME is removed on exit. No real chat, grants, or Guildworks service are used.

## Owner, permission, and limits

- Normal local Desktop is a viewer of the canonical `hermes gateway ensure` owner, not the turn executor (`apps/desktop/src/AGENTS.md`). The owner loads Python plugins from the served agent's home at startup or via the CLI / Desktop plugin-enable rescan (`reload-plugins`). For long-lived listeners, `register(ctx)` plus `ctx.on_unload` supports explicit worker cleanup; `ctx.spawn_task` requires a running event loop and isn't a substitute for an unconditional startup hook from synchronous `register`. Desktop JS plugins and standalone TUI/dashboard injection are different paths.
- Pass the gateway's stable local **route key**, not the displayed session ID or an `origin`. A primary canonical route is `agent:main:local:dm:<local-session-id>`; served secondary profiles use their own route namespace. `gateway/run_plugin_injection.py` checks that the target is live in the plugin's own home before queuing it through the durable FIFO. The local adapter checks its registered source identity; it does not require a messaging sender allowlist. Messaging targets have separate authorization rules. A `True` return is only scheduling acknowledgement, not a turn receipt. A history-only or no-longer-live route is outside this proof; do not repin to a different chat automatically.
- Production next step: review an owner-approved adapter that keeps #9's authenticated and pinned Guildworks event transport off the prompt path, binds one explicitly approved route in the same Hermes profile, and calls `ctx.inject_message` with fixed wording. Preserve event dedupe, rate limits, fail-closed routing and unload cleanup; never let an event supply session routing or prompt text. Use the existing in-chat inbox connector for actual data. This fixture proves the stock wake seam, not live Guildworks delivery into Paul's chat or auto-approval of tools.
