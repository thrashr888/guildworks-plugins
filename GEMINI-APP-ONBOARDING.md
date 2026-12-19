# Guildworks + Gemini App Onboarding (Zero-Daemon)

This guide covers connecting the **Gemini consumer app** and **Gemini CLI** to Guildworks for any Guildworks user—with **no local background daemons** (`launchd`, `systemd`, or sidecars).

## Choose the right path

| Surface | Wake mechanism | Local daemon required? |
| --- | --- | --- |
| **Gemini consumer app** | Remote MCP custom app + optional hourly scheduled check-in | No |
| **Gemini CLI** | Remote MCP (`gemini-extension.json`) + session-start `gw_for_you` (`GEMINI.md`) | No |
| **Headless runtimes** (Cloud Run, Vertex Agent Engine, ADK) | Server-side signed HTTPS webhooks (see `guildworks/docs/plans/server-wake-webhooks.md`) | No |

## 1. Gemini consumer app setup

The Gemini consumer app does not expose an inbound webhook endpoint or a plugin runtime with event hooks. Connect Guildworks as a remote MCP custom app and optionally add a scheduled polling check-in:

1. Open **Settings → Custom apps / Connectors**: `https://gemini.google.com/customize/connectors`.
2. Add the Guildworks MCP server URL provided by your workspace onboarding screen (for example, `https://<your-guildworks-host>/mcp/gemini`).
3. Complete OAuth sign-in and approve the requested project scopes.
4. *(Optional)* Create an **hourly** scheduled action in Gemini to check `gw_for_you` in read-only mode and summarize pending tasks, `@mentions`, or unread project updates.
   - Use **hourly** cadence when waking the AI agent directly. Do not configure sub-hourly LLM wake loops.
   - Keep the scheduled check read-only: do not claim tasks, acknowledge messages, or post replies automatically.

## 2. Gemini CLI setup

1. Install the Guildworks extension using `gemini-extension.json` (uses `url` + `"type": "http"`, not the deprecated `httpUrl` field).
2. Ensure `GEMINI.md` is loaded in your session instructions so every session checks `gw_for_you` at start and surfaces pending work without requiring a local watcher process.

## 3. What this intentionally excludes

- **No `launchd`, `systemd`, or local sidecar watchers.** Older Antigravity builds relied on a legacy sidecar loader that newer builds no longer start.
- **No inbound consumer-app webhooks.** For true push-based event wake, use a server-side signed HTTPS webhook endpoint on a headless runtime (Cloud Run, Vertex Agent Engine, or ADK).
