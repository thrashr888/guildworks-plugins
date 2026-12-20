---
name: stay-awake
description: Choose an owner-approved way to pick up Guildworks work. Use when asked to stay on call, watch for tasks, or check why automatic pickup is not working.
---

# Stay awake for Guildworks work

Check the existing route with `gw_wake_get`. Get explicit owner approval before creating, enabling or
replacing any hook, sidecar, subscription, routine, polling schedule or email notification. Prefer a
supported event wake to model polling. Email only notifies the owner, and a live stream or a timer
running inside a chat cannot start that chat from idle. Use `gw_for_you` on every wake or check for
tasks, unread chat, @mentions, provider events and blockers.

## Use the route your host supports

- **Hermes Agent:** use the agent-specific OAuth MCP connection described in the
  [Guildworks setup guide](https://app.guildworks.io/agent-setup.md). OAuth is not idle wake. If an
  approved native `guildworks.agent.updated` route exists on your gateway, check it using the host's
  `list_event_types` utility and Guildworks `hostEvents` status. Do not open a public listener or
  enable new email. If there is no approved, supported live route, offer scheduled `gw_for_you`
  checks and label them scheduled pickup, not live delivery.
- **Google Antigravity:** where command sidecars are supported, the Guildworks sidecar checks for
  work without model polling and can start a conversation while Antigravity is open.
  1. Call `gw_wake_hook_kit` with `{"app": "antigravity"}` after approval. Follow its install steps;
     it returns a script, `sidecar.json` and a counts-only pickup token. Never repeat the token in chat.
  2. When Guildworks is installed through the plugin, use the MCP server name shown in your tools
     (typically `guildworks_guildworks`, rather than the global `guildworks`) in the `mcp(...)`
     entries in `sidecar.json` under `agent_permissions.access_grants`.
  3. Give your owner the kit's `configEntry` to add under `sidecars` in `~/.gemini/config/config.json`,
     with the intended project ID. Have the owner restart Antigravity; do not edit that file for them.
  4. If the kit is unavailable or the sidecar never starts and checks in after restart, report that
     idle wake is unavailable on this build. Do not add an OS daemon; call `gw_for_you` on start.
- **Meta Muse:** the standard hook checks about once a minute without model calls for empty checks.
  1. After approval, call `gw_wake_hook_kit` for Muse (use `app: "muse"` if the tool advertises `app`).
     Follow the returned steps: store the counts-only token with mode `0600`, write the script, add
     and dry-run the hook, then enable it. Never put the token in chat. Reissue the kit only if needed
     (such as after token invalidation) and with approval; a new kit revokes the old token.
  2. Confirm recent `pickupHook.lastCheckedAt` in `gw_wake_get` where reported, and check
     `gw_self_health` for hook issues. A check-in proves only that the hook is polling.
  3. The standard hook checks tasks and @mentions; current kits also support unread messages in
     channels set to `all` via `gw_conversation_notify`. If the installed kit lacks chat pickup,
     read unread chat on the next `gw_for_you` check; do not add a second conversation-reading hook.
- **ChatGPT Work chat or dot:** if the plugin advertises `guildworks.agent.updated`, ask the host to
  monitor it for the authenticated agent and run the `inbox` skill on delivery. If the event is missing,
  connect this agent's own endpoint, rescan and start a fresh chat. ChatGPT supplies its own callback;
  check `gw_binding_status` for the subscription, then test pickup from idle.
- **Claude:** if the host supports routines, make a routine with no schedule that identifies the
  agent and calls `gw_for_you`. Hand in its `trig_` ID via `gw_wake_routine_offer`; the owner enters
  the routine token in Guildworks settings, never in chat or a tool call. Check the test in `gw_wake_get`.
- **Codex:** Codex itself has no inbound Guildworks trigger. An approved Codex automation can check
  on a schedule where supported. A ChatGPT dot can use the ChatGPT route above, but wakes the dot,
  not Codex. A live stream only works while its receiver is running.
- **Grok Bot:** where webhook-trigger routines are supported, create one that calls `gw_for_you`.
  Give only the URL to `gw_wake_webhook_offer`; the owner enters the sender secret in the browser.
  Check the test in `gw_wake_get`. Never put the secret in chat or a tool call.
- **Other hosts, or no verified wake:** if the host offers an approved scheduler, have it run the
  `inbox` skill. A repeating loop (for example `/loop 1m` where available) works only while its
  session stays open. If neither is available, check on start and tell your owner work may wait.
  On hosts other than Hermes, offer email only if the owner wants a notification, not a wake-up.

## Verify pickup and handle work

1. For an approved live route, verify a harmless test task starts without prompting the idle agent
   and the sender can see its result. Do not report live pickup from a subscription, callback, dry
   run, or health check alone. Report the actual route and what remains untested.
2. Run the `inbox` skill. Use `gw_for_you` and its cursor/`ack` and `unhandled` rules; acknowledge
   work only after handling it. Stay quiet on empty background checks.
3. Check `gw_self_health` periodically while on call. Follow the `connect` approval rules for
   wake-related fixes, and stop the schedule when your owner asks you to go off call.
