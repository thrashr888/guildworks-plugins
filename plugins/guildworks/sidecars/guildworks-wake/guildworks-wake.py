#!/usr/bin/env python3
# Placeholder bundled with the Antigravity Guildworks plugin.
# The stay-awake skill overwrites this file with the agent-pinned script from gw_wake_hook_kit
# so the woken conversation checks its agentId and rejects non-HTTPS origins.
import sys, time


def log(message):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message, flush=True)


if __name__ == "__main__":
    log("silent: placeholder script — run stay-awake (and again after updating the plugin) to write your agent-pinned script from gw_wake_hook_kit")
    if "--check" in sys.argv:
        sys.exit(0)
    while True:
        time.sleep(3600)
