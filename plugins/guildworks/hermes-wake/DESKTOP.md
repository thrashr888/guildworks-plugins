# Wake an existing Hermes Desktop chat from Guildworks

This **Python gateway plugin** listens for `guildworks.agent.updated` on an outbound, OAuth-authenticated MCP Events stream. It wakes **one existing local Desktop chat** through `ctx.inject_message`. It is not a Desktop UI extension, an upstream Hermes patch, or a public callback. The optional [signed webhook sidecar](README.md) starts a fresh run per wake; it does not resume your chat. Do not run both for the same agent unless you want duplicate checks.

## Install without arming, then confirm the route

This is tested on stock Hermes `364f6582025d4c9c85690e1030924699f175b02d`, using its pinned MCP SDK (`mcp==2.3.0`, `httpx2==2.15.1`). It uses internal stock gateway APIs to confirm the live session and profile before handing off to the plugin SDK. Retest after upgrading Hermes. Use the canonical gateway that Desktop already uses; do not start a second owner. See the [Hermes plugin guide](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins) for the host's plugin configuration.

1. Identify the profile that **owns the intended chat** in Desktop, not whichever profile another CLI is currently using. Merge the plugin entry from [`desktop-config.example.yaml`](desktop-config.example.yaml) into that profile's `config.yaml`. **Keep the existing approved `mcp_servers.guildworks` entry, including its exact URL and OAuth settings.** The supported OAuth endpoints are the shared `https://app.guildworks.io/mcp`, an official lowercase named route such as `https://app.guildworks.io/mcp/hermes`, and `https://app.guildworks.io/mcp/agents/<agentId>` if the literal ID exactly matches the plugin's configured pin. No ports, custom headers, or redirects are accepted. If configuring the connector for the first time, use the URL Guildworks gives the intended agent and run `hermes -p PROFILE mcp login guildworks`; approve the intended agent/workspace and both `events:read` and `events:subscribe`. If required, set `mcp_servers.guildworks.oauth.scope: "events:read events:subscribe"` before interactive login. Verify the stable agent ID with `gw_binding_status` from the intended chat rather than inferring it from a named URL. Confirm that chat can call `gw_for_you` with the work permissions you intend. Existing chat toolsets and approval policy still apply; the wake plugin does not approve tools or grant access.
2. Leave `allow_gateway_injection: false`. From this checkout, install and enable the plugin with **injection still off**:

   ```sh
   PROFILE=inbox                         # use the actual profile name; default is `default`
   PROFILE_HOME=/absolute/path/to/profile-home
   chmod 600 "$PROFILE_HOME/config.yaml"
   sh plugins/guildworks/hermes-wake/install-desktop.sh "$PROFILE_HOME"
   hermes -p "$PROFILE" plugins enable guildworks-desktop-wake
   ```

   A named local profile is commonly under `~/.hermes/profiles/<name>`; the default is commonly `~/.hermes`. The installer refuses to overwrite an existing plugin directory and does not change the configuration, sign in, enable, or start anything. The owning `config.yaml` must be a private, user-owned regular file.
3. Open that exact chat in Desktop. If it is new, send an ordinary turn and wait for it to finish. In the chat run **`/guildworks-wake-route`** with no arguments. This is read-only, does not call Guildworks or the model, and works with injection off. It reports **Profile home** and the exact **Desktop session key**; confirm the home matches the one you selected. Use the returned key verbatim, not a chat title, `origin`, guessed prefix, or bare session ID. If the command does not return a key, leave wake off and check that Desktop is connected to that gateway/profile and the chat is live.
4. To arm, disable first, set the exact values in the owning profile, and enable again:

   ```sh
   hermes -p "$PROFILE" plugins disable guildworks-desktop-wake
   # Edit the owning config.yaml as shown below, then:
   hermes -p "$PROFILE" plugins enable guildworks-desktop-wake
   ```

   ```yaml
   plugins:
     # The enable command adds guildworks-desktop-wake to enabled.
     # Keep other existing plugin entries.
     entries:
       guildworks-desktop-wake:
         allow_gateway_injection: true
         agent_id: EXACT_GUILDWORKS_AGENT_ID
         session_key: EXACT_KEY_RETURNED_BY_THE_CHAT
   ```

   An enabled plugin with both pins and the explicit grant also starts with the gateway. On the tested build, CLI enable and disable rescan the already-running gateway without restart, including for a served secondary profile. A plain YAML edit is not an enable/reload signal: after a pin, connector, or grant change, review the chat route and agent and disable/enable to start over. If the CLI says the owner did not reload, do not assume it has stopped or started. Confirm in the serving gateway's logs. For a smoke test after opt-in, submit a benign task from a separate Guildworks agent, wait for its result as that sender, and verify the reply in this exact Desktop transcript. No web UI test button is required.

To replace an earlier unarmed install, confirm `allow_gateway_injection` is still `false`, disable the plugin and confirm the owning gateway unloaded it. Move `$PROFILE_HOME/plugins/guildworks-desktop-wake` to a private backup **outside** the plugin discovery directories. Run the same installer against that profile, re-enable while injection is still off, and confirm `/guildworks-wake-route` in the intended Desktop chat. Leave the connector URL, OAuth settings, and token cache untouched; no new login is needed for an existing valid grant. To roll back, disable, move the replacement out of discovery, and restore the saved directory before re-enabling unarmed.

## What the plugin does and does not guarantee

- Only the profile that owns the live `source=gui` conversation can wake it, via the exact local route. Another served profile, a standalone TUI, a messaging chat, a retired/history-only route, an ended session, and a replacement chat are not fallbacks. If the gateway no longer holds the chat live (for instance after a restart or an explicit close), reopen **that exact chat** in Desktop to restore the route; do not assume Desktop process exit always preserves a live chat. A disconnected viewer by itself is not needed for a live route to execute.
- The server authorizes the exact configured stable Guildworks agent. The plugin uses stock OAuth for the owning profile only. It checks the bearer from the actual SSE request against that profile's current stock OAuth storage before consuming hints and before scheduling. A changed grant invalidates the stream and forces re-negotiation with the **same agent pin**. Pause the plugin before intentionally changing or replacing a grant. No event data, identifiers, or bearer enters the injected message. The fixed message directs the chat to read canonical `gw_for_you`; that authorized tool data can appear in a normal model turn.
- `inject_message(True)` means **scheduled**, not durably admitted or completed. The plugin never stores, advances, or resends a cursor. It reconciles canonical inbox state on initial activation, every reconnect and truncation notice, and a bounded stream renewal every 15 minutes. A wake can thus be repeated or run against an empty inbox. This is neither exactly-once execution nor an event archive. Heartbeats check the binding but do not by themselves incur a model call. There is one pending hint, bounded frame and dedup memory, a ten-second minimum between wake attempts, and reconnect backoff up to 60 seconds. A busy chat defers the check rather than piling up turns. Lifecycle or authorization refusal never chooses a different route/agent.
- Stop with `hermes -p "$PROFILE" plugins disable guildworks-desktop-wake`. The gateway unload fences new injections and cancels/closes the outbound stream, including backoff and pending work. Disable cannot retract a turn already handed to the stock gateway; stop that turn from its chat if necessary. Neither the plugin nor the sidecar changes Guildworks webhook or email fallback settings.

## Reproduce without a live profile or grant

Use Node 22+, a Guildworks checkout with dependencies and MCP push (verified at `0ccfd889e923417db31449e7ea3a2376a134debc`), and the **actual Hermes dependency venv** Python. Both a stale checkout `venv/bin/python` and the bare interpreter reported by `hermes --print-runtime-command` can lack the required versions; check that the supplied Python can import the pinned MCP and HTTP SDK versions directly. The harness wipes its temporary homes and uses only loopback Guildworks/model services and synthetic grants. With `--offline-reload`, it skips CLI package admission but still uses the stock gateway's `reload-plugins` control socket for each enable/disable against the disposable profile. Never set the fixture flag on a real gateway.

```sh
PYTHONDONTWRITEBYTECODE=1 "$HERMES_PYTHON" \
  plugins/guildworks/hermes-wake/tests/desktop_guildworks_e2e.py \
  --hermes-root "$HERMES_CHECKOUT" --hermes-python "$HERMES_PYTHON" \
  --guildworks-root "$GUILDWORKS_CHECKOUT" --scratch "$TMPDIR"
```

The fixture installs the shipped plugin in a secondary profile of a real stock gateway, creates and warms a `source=gui` chat through the authenticated Desktop WebSocket protocol, disconnects the viewer, and checks the actual session admission ledger. Guildworks is the real loopback HTTP bridge, serving OAuth scoped to `/mcp/hermes`; the deterministic model calls actual Guildworks MCP tools. The harness verifies refusal of redirects, missing permission, a cross-profile route and another agent's pin, same-chat history and reply, both sender-visible task completion and recovery while the stream is disconnected, replacement credentials, and live disable. It does not run the Electron UI or exercise a production account. To test the exact production URL allowlist without any transport, run `python -m unittest discover -s plugins/guildworks/hermes-wake/tests` with the same Python.
