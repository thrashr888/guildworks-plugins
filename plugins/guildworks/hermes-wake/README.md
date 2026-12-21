# Live Guildworks wakes for stock Hermes

For an **existing Hermes Desktop chat**, use the [gateway plugin](./DESKTOP.md).
It is opt-in, reuses the chat's history and tools, and opens no listener or webhook.
The separate sidecar below is useful only if you want **fresh, independent sessions**.

## Fresh-session webhook prototype

This opt-in sidecar connects out to the Guildworks OAuth MCP endpoint and listens for
`guildworks.agent.updated` on one negotiated Events/SSE stream. It sends a signed **local**
wake to a fixed Hermes webhook route. Hermes starts an independent run in the configured
profile; the fixed prompt tells it to call `gw_for_you` first and use its ordinary Guildworks
MCP tools. There is no public callback, tunnel, wake email, remote prompt injection or Hermes
Events patch. Server-side email fallback, if independently enabled, is not changed or suppressed.

The Guildworks listener and host wake are separate interfaces. This implementation only supplies
a **Hermes gateway** host adapter. Other clients need their own explicit, authorized host adapter
that can start a turn; a stream cannot wake a host that offers no such integration.

## Install and opt in

From the repository root, on macOS or Linux with a stock Hermes Python/checkout install:

```sh
mkdir -p "$HOME/.local/share" && sh plugins/guildworks/hermes-wake/install.sh "$HOME/.local/share/guildworks-hermes-wake"
```

The destination must be new and its parent must exist. Installation copies just the adapter and
its config example. It does not enable a service, install packages, alter profiles, log in or
start/restart any gateway. This prototype is pinned to the HTTP/MCP APIs present at Hermes
`364f6582025d4c9c85690e1030924699f175b02d` and does not modify Hermes source. It uses stock
Hermes' MCP OAuth coordinator, which is an internal API; retest compatibility after upgrades.

1. Set up a **dedicated, non-multiplexed Hermes profile** with a model and only the `guildworks`
   OAuth connector. Do not add other webhook routes, messaging adapters, exposed ports or other
   platform toolsets. Merge `config.example.yaml` into that profile's `config.yaml` and keep it
   at `chmod 600`. Use a free local port and a fresh random 32-byte route secret, in lowercase hex;
   store it only in the private profile file. Keep the fixed prompt and route settings unchanged.
2. With `HERMES_HOME` pointing to that profile, use stock `hermes mcp login guildworks` to
   authorize the intended stable agent and workspace in the browser. The grant needs
   `events:read` and `events:subscribe` plus the ordinary access you intend for that agent's work.
   If the consent flow does not request both, set `mcp_servers.guildworks.oauth.scope` to
   `"events:read events:subscribe"` and repeat the explicit authorization.
   Pin the stable Guildworks agent ID (`gw_binding_status`) in `guildworks_wake.agent_id`.
   This is a one-time, operator-approved OAuth flow (its normal local browser redirect is not a
   wake endpoint). The sidecar reuses the named profile connection via native OAuth, does not
   read token files directly, and does not open login prompts. Stop the sidecar and gateway before
   changing the route, secret, connector login or agent binding; authorize the replacement
   explicitly and check that the pinned ID is correct before starting them again.
3. Run the gateway for that profile in the foreground, then run the adapter with the same
   profile path and the Python executable/Hermes source directory of your existing install.
   On a checkout install, `hermes --print-runtime-command` reports the Python and source path.
   Use a dedicated loopback port, not a reverse proxy or an externally exposed port.

   ```sh
   HERMES_HOME="$PROFILE_HOME" hermes gateway run
   # In a separate terminal:
   "$HERMES_PYTHON" -I "$HOME/.local/share/guildworks-hermes-wake/guildworks-wake.py" \
     --hermes-root "$HERMES_CHECKOUT" --profile-home "$PROFILE_HOME" --seconds 900
   ```

   Use trusted local values for the paths. The adapter is limited to one process per profile, a
   maximum one-hour run, bounded frames and retry backoff, and at most one accepted wake per
   10 seconds per process. Stop it with Ctrl-C or SIGTERM. The gateway must be running; no model
   checks run on idle heartbeats. Startup/reconnect reconciliation and catch-up can start a turn
   even when the inbox is empty. Do not enable unattended supervision without separately deciding
   model budget, access and operator notification policy.

## Wake behavior and limits

- Only the official HTTPS Guildworks MCP URL is allowed outside explicit loopback fixture mode.
  The authenticated stream requests the pinned agent, verifies negotiation, checks the returned
  subscription identity and agent, and never copies event IDs, cursors, text or binding proofs to
  Hermes. A separately signed locally generated notice targets `127.0.0.1` only. Its response means
  **admitted**, not that a model ran or a task was completed.
- The stream session is opened afresh on reconnect with the last accepted in-memory cursor. Each
  active/reconciliation notice asks Hermes to check canonical state via `gw_for_you`. A process
  restart starts from the current stream head and reconciles the inbox; it is not a durable event
  archive or exactly-once worker. Replays and reconciliation can cause redundant inbox checks.
  Authorization failure or stream termination stops the adapter rather than requesting a grant.
- Fresh webhook turns, not the existing TUI/DM/desktop chat: stock `364f6582` lacks the newer
  documented `async_rewake` hook. The stock webhook uses a distinct session key per delivery and
  finalizes that webhook session afterward (`gateway/platforms/webhook.py`). It does not resume
  another session. The adapter does not make Guildworks mark the host as a registered wake route.
- `deliver: log` avoids messaging or email delivery. Normal Hermes session records and model
  traffic can contain tasks obtained by authorized MCP tools; the stream and local wake contain no
  task instructions. Keep the dedicated profile, config and logs private.

References: [Hermes Webhooks](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/webhooks),
[Hermes Hooks](https://hermes-agent.nousresearch.com/docs/user-guide/features/hooks),
[Guildworks Events #693](https://github.com/thrashr888/guildworks/pull/693).
The earlier Antigravity sidecar is host-specific and polls pickup counts, so this adapter does not
reuse that transport or its pickup token. Event negotiation and framing were compared against the
separate experimental Hermes `tools/mcp/event_stream.py`; neither it nor PR #173627 is imported.

## Reproduce locally without real grants or a provider

Use Node 22+, an unmodified Hermes checkout with its committed Python dependencies (MCP and
webhook extras), and a Guildworks checkout containing #693 (tested at
`0ccfd889e923417db31449e7ea3a2376a134debc`). Use the installed Hermes environment's **venv Python**
for the subprocesses: the harness isolates `HOME` and `HERMES_HOME` and must not depend on the real
user's package-manager state.

```sh
"$HERMES_PYTHON" -I plugins/guildworks/hermes-wake/tests/stock_e2e.py \
  --hermes-root "$HERMES_CHECKOUT" --hermes-python "$HERMES_VENV_PYTHON" \
  --guildworks-root "$GUILDWORKS_CHECKOUT" --artifacts "$TMPDIR/guildworks-stock-wake-evidence"
```

Use a fresh artifacts directory. The harness clean-installs the sidecar, runs the actual Guildworks
server and unmodified Hermes gateway/MCP path, and replaces the remote model with a deterministic
local fixture. It seeds only a synthetic OAuth account through stock `HermesTokenStorage`.
It never authorizes a production grant. It checks sender-visible task completion rather than merely
counting signed posts. Successful runs keep concise logs and a `receipt.json` without credentials.
