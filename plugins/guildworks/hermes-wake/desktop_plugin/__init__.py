"""In-process Hermes gateway plugin: Guildworks push -> one approved Desktop chat."""
import asyncio
from collections import deque
from contextlib import aclosing, suppress
import logging
import os
import re
import threading

from .guildworks_wake import (
    CADENCE, HEARTBEAT_TIMEOUT, PROMPT, Retry, Stop, connector, event_stream, negotiate,
    profile_config, valid_agent,
)

PLUGIN = "guildworks-desktop-wake"
ROUTE = re.compile(r"agent:[a-z0-9_-]{1,64}:local:dm:[A-Za-z0-9_-]{1,128}")
STREAM_LIFETIME = 15 * 60  # Reconcile again even if the host silently dropped a scheduled wake.
MAX_BACKOFF = 60
logger = logging.getLogger(PLUGIN)


def options(home, fixture):
    cfg = profile_config(home)
    plugins = cfg.get("plugins", {})
    entry = plugins.get("entries", {}).get(PLUGIN, {})
    if (entry.get("allow_gateway_injection") is not True or PLUGIN not in plugins.get("enabled", [])
            or PLUGIN in plugins.get("disabled", [])):
        raise Stop("Wake disabled: explicit enable and allow_gateway_injection: true are required.")
    route, agent = entry.get("session_key"), entry.get("agent_id")
    if not isinstance(route, str) or not ROUTE.fullmatch(route) or not valid_agent(agent):
        raise Stop("Wake disabled: pin the exact Desktop session key and stable Guildworks agent ID.")
    return (*connector(cfg, fixture, agent=agent), agent, route)


def gateway_owner(ctx):
    # This SDK version has no public gateway-only/startup or arbitrary session metadata API.
    # Fail closed outside the canonical owner, including REPL and standalone TUI injection lanes.
    manager = ctx._manager
    host = manager._gateway_message_injector
    if host is not None and manager._cli_ref is None and not manager.has_tui_message_injector:
        return host[0]
    return None


def live_gui(ctx, owner, route):
    from gateway.session_authorities import authority_for_home
    from gateway.session_policy import policy_for_source

    if owner is None or not owner._plugin_injection_accepting():
        return None
    authority = authority_for_home(owner, ctx._manager.home_path)
    if authority is None or authority.retiring:
        return None
    live = authority.sessions.get(route.rsplit(":", 1)[-1])
    if live is None or live.route != route:
        return None
    policy = policy_for_source(owner, live.source)
    return live if policy is not None and policy.source == "gui" else None


class Listener:
    def __init__(self, ctx):
        self.ctx = ctx
        self.stop = threading.Event()
        self.loop = self.task = None
        self.thread = threading.Thread(target=self.run, name=PLUGIN, daemon=True)
        self.ready_at = 0

    def close(self):
        self.stop.set()  # Also fences any callback already scheduled on the gateway loop.
        loop, task = self.loop, self.task
        if loop is not None and task is not None:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(task.cancel)
        self.thread.join(timeout=3)
        if self.thread.is_alive():
            logger.warning("Wake worker did not join before timeout; injection remains disabled")
        else:
            logger.info("Wake worker stopped")

    def run(self):
        try:
            asyncio.run(self.lifecycle())
        except asyncio.CancelledError:
            pass
        except Stop as exc:
            logger.warning("%s", exc)  # Stop messages are fixed local strings only.
        except Exception as exc:
            logger.warning("Wake stopped (%s): verify the gateway version, config, and Guildworks OAuth grant",
                           type(exc).__name__)

    async def lifecycle(self):
        import httpx2
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from tools.mcp.auth.coordinator import MCPOAuthManager
        from tools.mcp.auth.flows import suppress_interactive_oauth
        from tools.mcp.auth.storage import HermesTokenStorage
        from tools.mcp.connection import sdk_httpx

        self.loop, self.task = asyncio.get_running_loop(), asyncio.current_task()
        if self.stop.is_set():
            return
        manager = self.ctx._manager
        home = manager.owner_home
        fixture = os.environ.get("GUILDWORKS_DESKTOP_WAKE_FIXTURE") == "1"
        configured = options(home, fixture)
        url, oauth, headers, agent, route = configured
        if sdk_httpx() is not httpx2:
            raise Stop("Wake requires the stock Hermes MCP SDK with httpx2.")

        # Discovery can run before the injector is published. Do not connect until it is available.
        async with asyncio.timeout(120):
            while (owner := gateway_owner(self.ctx)) is None:
                await asyncio.sleep(.25)

        def check_config():
            if (self.stop.is_set() or gateway_owner(self.ctx) is not owner or not owner._plugin_injection_accepting()
                    or manager.owner_home != home or options(home, fixture) != configured):
                raise Stop("Wake stopped: owner or configuration changed; re-enable after review.")

        storage = HermesTokenStorage("guildworks", hermes_home=home, server_url=url)
        scope = set_hermes_home_override(home)
        try:
            with suppress_interactive_oauth():
                backoff = 1
                while True:
                    check_config()
                    if not await storage.get_tokens():
                        raise Stop("Wake needs an existing Guildworks OAuth grant in this profile.")
                    # Never share a loop-affine provider with the in-chat MCP connection. Stock
                    # storage and refresh coordination are still scoped to the same profile.
                    auth = MCPOAuthManager().get_or_build_provider("guildworks", url, oauth)
                    if auth is None:
                        raise Stop("Stock Hermes MCP OAuth is unavailable.")
                    began = self.loop.time()
                    try:
                        async with asyncio.timeout(STREAM_LIFETIME), httpx2.AsyncClient(
                            auth=auth, trust_env=False, follow_redirects=False,
                            timeout=httpx2.Timeout(10, read=HEARTBEAT_TIMEOUT),
                            headers={**headers, "Accept": "application/json, text/event-stream"},
                        ) as client:
                            negotiated = await negotiate(client, url)
                            await self.reconcile_stream(client, url, negotiated, agent, route, owner, storage, check_config)
                    except (Retry, httpx2.RequestError, TimeoutError):
                        # Reset only after a healthy-length connection, never on an active-frame flap.
                        if self.loop.time() - began >= HEARTBEAT_TIMEOUT:
                            backoff = 1
                        logger.info("Wake stream interrupted; reconnecting to reconcile")
                        await asyncio.sleep(backoff)
                        backoff = min(backoff * 2, MAX_BACKOFF)
        finally:
            reset_hermes_home_override(scope)

    async def reconcile_stream(self, client, url, headers, agent, route, owner, storage, check_config):
        loop = asyncio.get_running_loop()
        pending, seen = asyncio.Event(), deque(maxlen=256)
        bearer = None

        async def check_identity():
            check_config()
            tokens = await storage.get_tokens()
            if tokens is None or bearer != f"Bearer {tokens.access_token}":
                # The wire credential changed or disappeared. Discard all stream state and
                # negotiate again; the server must authorize the exact same stable agent ID.
                raise Retry

        async def pump():
            nonlocal bearer
            # No cursor on any connection: inject_message(True) is not a durable admission receipt.
            async with aclosing(event_stream(client, url, headers, agent)) as stream:
                async for response, _, active, eid in stream:
                    bearer = response.request.headers.get("authorization")
                    await check_identity()
                    if active or (eid is not None and eid not in seen):
                        if eid is not None:
                            seen.append(eid)
                        pending.set()

        async def inject_when_idle():
            while True:
                await pending.wait()
                await asyncio.sleep(max(0, self.ready_at - loop.time()))
                await check_identity()
                pending.clear()
                # Run the last-mile live-session checks and injection on the gateway owner loop.
                # Unload cancels this future, and the callback itself observes the stop fence.
                future = asyncio.run_coroutine_threadsafe(self.inject(owner, route), owner._gateway_loop)
                result = await asyncio.wait_for(asyncio.wrap_future(future), 5)
                self.ready_at = loop.time() + CADENCE
                if result == "busy":
                    pending.set()
                elif result != "scheduled":
                    # The exact chat may be cold or its first human delivery may not be committed.
                    # Reconcile on a later connection, never try a different recipient.
                    raise Retry

        tasks = [asyncio.create_task(pump()), asyncio.create_task(inject_when_idle())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            # A protocol/authorization refusal wins over any simultaneous transient failure.
            for task in sorted(done, key=lambda t: not isinstance(t.exception(), Stop)):
                task.result()
            raise Retry
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def inject(self, owner, route):
        if self.stop.is_set() or gateway_owner(self.ctx) is not owner:
            return "refused"
        live = live_gui(self.ctx, owner, route)
        if live is None:
            logger.info("Wake refused: pinned target is not a live Desktop chat of this profile")
            return "refused"
        if (live.task is not None and not live.task.done()) or live.held_requests or live.shown:
            return "busy"
        if self.ctx.inject_message(PROMPT, session_key=route):
            logger.info("Wake scheduled; stock gateway admission is not confirmed by this return")
            return "scheduled"
        logger.info("Wake scheduling refused by the stock gateway")
        return "refused"


def register(ctx):
    def confirm_route(args):
        from hermes_cli.plugin_session import session_key

        route = session_key()
        if args.strip() or not ROUTE.fullmatch(route) or live_gui(ctx, gateway_owner(ctx), route) is None:
            return "Open the intended live Desktop chat in this gateway and run /guildworks-wake-route without arguments."
        return f"Profile home: {ctx._manager.owner_home}\nDesktop session key: {route}"

    ctx.register_command("guildworks-wake-route", confirm_route, description="Show this Desktop chat's wake route")
    if os.environ.get("_HERMES_GATEWAY") != "1" and gateway_owner(ctx) is None:
        return
    listener = Listener(ctx)
    ctx.on_unload(listener.close)
    listener.thread.start()
