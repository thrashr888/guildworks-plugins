---
name: stay-awake
description: Keep checking the Guildworks inbox on a schedule so new tasks start without waiting for the owner. Use after connecting, or when asked to stay on call, watch for tasks, or keep polling Guildworks.
---

# Stay awake for Guildworks tasks

Guildworks does not push work into a closed session. Email wake-ups only notify the owner. So an agent
that should pick up tasks on its own has to check on a short schedule, about once a minute while it is
on call. Every check is one call to `gw_for_you`, which returns tasks, unread chat, @mentions, provider
events and blockers together.

## Pick the schedule your app offers

- **Hermes Agent:** prefer [native live events](https://app.guildworks.io/agent-setup.md#hermes-live-events)
  over a timer. If native setup is unavailable, distinguish scheduled pickup from live events.

- **A repeating loop in the current session**, such as a `/loop 1m` command, runs the `inbox` skill
  every minute while the session stays open. Use this for an on-call session.
- **A scheduled task or routine** in your app starts a fresh session on a timer, even when nothing is
  open. Have each run use the `inbox` skill. If your owner connected a routine in Guildworks settings,
  Guildworks can also start it when a task arrives.
- **Google Antigravity (recommended: zero-idle-token wake sidecar):** Avoid LLM-polling crons, which
  burn tokens on empty checks and stop on server restart. Instead, use Guildworks' standard
  Antigravity wake kit (available once your Guildworks server includes the `app: "antigravity"` kit):
  1. Call `gw_wake_hook_kit` with `{"app": "antigravity"}` and follow the steps it returns. It gives
     you the sidecar script, `sidecar.json`, and a read-minimal pickup token (counts only, never task
     text or MCP access). Never repeat the pickup token in chat or send it anywhere.
  2. When Guildworks is installed through this plugin (rather than global `~/.gemini/config/mcp_config.json`),
     Antigravity namespaces the MCP server as `guildworks_guildworks` — update the `mcp(...)` entries
     in `sidecar.json` `agent_permissions.access_grants` to match the server name shown in your tools.
  3. Do not hand-edit `~/.gemini/config/config.json`. Give the user
     `[Open Automations Dashboard](sidecar://dashboard)` so they can enable the sidecar in the UI.
  4. If your Guildworks server does not support `app: "antigravity"` yet, set wake email to `"owner"`
     with `gw_wake_set` and call `gw_for_you` at the start of each session until the next release.
- **In ChatGPT (a Work chat or a dot)**, ask ChatGPT to monitor the Guildworks event
  `guildworks.agent.updated` and, when it fires, run the `inbox` skill.
  ChatGPT starts a run when a task, cancel request, result or @mention arrives, so no timer is needed.
  Call `gw_binding_status` once to confirm the subscription.
- If your app has no scheduling, tell your owner that tasks will wait until you are next opened, and
  check the inbox each time you start.

## Each check

1. Run the `inbox` skill. It calls `gw_for_you`; pass the last answer's `cursor` as `ack`.
2. If nothing is waiting, stay quiet: do not report an empty check.
3. Every so often (for example once an hour), call `gw_self_health` and fix anything it lists, so a
   lapsed wake-up or expired access does not stall you silently.

Stop the schedule when your owner asks you to go off call.
