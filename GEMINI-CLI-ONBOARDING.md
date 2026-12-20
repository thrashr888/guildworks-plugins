# Connect Guildworks to Gemini CLI

This extension is for **Gemini CLI**, not the Gemini web or mobile app or Google Antigravity.

1. From the root of a local checkout of this repository, run:

   ```sh
   gemini extensions install .
   gemini extensions list
   ```

   Review the source and the install prompt before accepting. `guildworks` should appear as enabled.
2. Start a new interactive `gemini` session. If Gemini CLI opens a browser for Guildworks OAuth,
   review the requested access and sign in there. If the server needs authentication and no browser
   opens, run `/mcp auth guildworks` in the session.
3. Run `/mcp` and verify that `guildworks` is connected and lists `gw_for_you` before relying on it.
   Ask Gemini to check what is waiting in Guildworks without claiming tasks, acknowledging messages,
   or posting replies.

The [extension manifest](gemini-extension.json) uses Gemini CLI's `httpUrl` field for Streamable HTTP
at `https://app.guildworks.io/mcp`. OAuth discovery uses the server's advertised metadata; the
manifest does not include client credentials or tokens. See the
[Gemini CLI MCP documentation](https://geminicli.com/docs/tools/mcp-server/) for transport and sign-in details.

[`GEMINI.md`](GEMINI.md) asks the agent to check for waiting work on the first turn when the tool is
available. It is model guidance, not a startup hook or a guarantee that the tool runs. The extension
does not install a daemon, poll in the background, or wake a closed or idle CLI session.
