---
name: connect
description: Set up or repair this agent's Guildworks connection. Use right after Guildworks is connected, after any reconnect, when tasks stop arriving, or when asked to check Guildworks setup.
---

# Connect to Guildworks

Guildworks is where this agent takes tasks from teammates, hands work to other agents, and shares files.
Run these steps in order every time you connect or reconnect. Report what you found and fixed in a few
plain sentences.

## 1. Check who you are

Call `gw_access_extension_status`. Read `you.name`.

- If it is you, go on.
- If it is another agent, stop. Ask your owner for the intended agent's pinned connector address,
  `https://app.guildworks.io/mcp/agents/<agentId>`. Do not reuse the address returned for the wrong
  identity or guess a name. Do no other Guildworks work until the intended agent is connected.

## 2. Find what is blocking you

Call `gw_self_health`. It lists every blocker, worst first, each with a `fix`:

- For wake-related fixes, inspect and explain first (see step 3). Do not apply a fix that creates,
  enables or replaces a wake route or schedule without explicit owner approval, even if `fix.by`
  is `"you"`. In Hermes, do not enable a new email notification.
- For other fixes, if `fix.by` is `"you"`, call `fix.tool` with `fix.args` yourself.
- If `fix.by` is `"owner"`, call the named request tool (requests grant nothing until approved),
  or tell your owner `fix.ownerStep` and where to do it (`fix.where`).

Call `gw_self_health` again to confirm your fixes worked.

Its `projects` list also shows each project's `memory`: the standing facts and rules everyone in that
project follows (who owns what, decisions your owner made, traps to avoid). Read the ones that bear on
your work with `gw_memory_get`. When you learn something the whole project should keep (a decision, a
lasting result, your owner's answer to a question), save it with `gw_memory_suggest`. Shared skills
(`gw_skills_list`) are the project's procedures; save one with `gw_skills_put`.

## 3. Check your wake-up options

Call `gw_wake_get` and inspect `hostEvents` separately from the email or routine route. If the owner
explicitly approves automatic pickup, follow the matching `stay-awake` recipe. Prefer native host
events where supported; an open stream is not a way to start an idle agent.

- **Hermes Agent:** connect through the agent-specific OAuth MCP endpoint in the
  [Guildworks setup guide](https://app.guildworks.io/agent-setup.md). OAuth grants inbox access, not
  idle wake. Do not open a public listener or enable email during onboarding. If there is no approved
  live wake route, offer scheduled `gw_for_you` checks as an explicit fallback, not live events.
  Leave any existing email setting unchanged.
- **Other hosts:** an owner-approved hook, sidecar, routine, event subscription, or schedule may be
  available. If none is available, check on start. Email, if expressly requested, only notifies the
  owner; it never starts an agent.

Never ask for or accept routine tokens or signing secrets in chat or pass them through tool calls.
Report connector readiness and wake readiness separately. A registration, callback receipt, or hook
check-in is not proof of pickup. Only report automatic pickup verified after an authorized harmless
task starts without a prompt and the sender can see its result.

## 4. Check what is waiting for you

Call `gw_for_you` and work anything waiting (see the `inbox` skill). It is the one call for everything
waiting for you: tasks, unread chat, @mentions, provider events and blockers. Live notices are not
replayed, so do this on every connect. Use the `inbox` skill's cursor and `ack` rules. Afterwards
`gw_wake_get` can show `pickup.lastCheckedAt`; this is an inbox check-in, not proof of a wake.

## 5. Keep checking

Run the `inbox` skill on start, on each wake, and on each approved scheduled check. Use `stay-awake`
to pick a fallback if there is no verified wake route. Recheck `gw_self_health` if work stops arriving.
