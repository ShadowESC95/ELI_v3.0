"""ELI's local server, for a bundle that reaches the core over it.

A bundle that is a program of its own (ELI VR is a Godot application) cannot call into ELI's
Python. It says ``"needs": ["server"]`` in its description, and ELI makes sure its local server
is answering before the bundle starts: the one already running if there is one, otherwise one
started here, on this machine only, and stopped again when the bundle closes.

While ELI's window is open and such a bundle is installed, that server answers all along
(`keep_for_products`), so one opened from its own icon finds this ELI.
"""

from __future__ import annotations

import contextlib
import os
import logging
import threading
import time
from collections.abc import Iterator
from typing import Any

log = logging.getLogger("eli.bundles")

START_SECONDS = 30.0


def running(port: int) -> bool:
    """Whether ELI, and not some other program, is serving on this port."""
    from eli.runtime.server_util import probe_eli_server

    return bool(probe_eli_server(port).get("eli_running"))


_held: list[Any] = []
_held_lock = threading.Lock()


def _start(port: int) -> Any:
    import uvicorn

    from api.server import app

    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=port, log_level="warning", loop="asyncio"
        )
    )
    threading.Thread(
        target=server.run, name="eli-bundle-server", daemon=True
    ).start()
    return server


def start() -> tuple[int | None, Any]:
    """Have ELI's local server answering in this process. Gives its port and, when it had to
    be started here, the server, for the caller to stop (`server.should_exit = True`). The port
    is None when it could not be had: the bundle still opens, and says ELI is not there."""
    from eli.runtime.server_util import effective_api_port, free_port_after, port_in_use

    port = effective_api_port()
    if running(port):
        return port, None
    if port_in_use(port):
        moved = free_port_after(port)
        log.warning("port %s is held by another program; ELI serves on %s", port, moved or "none")
        if not moved:
            return None, None
        port = moved
    os.environ["ELI_API_PORT"] = str(port)
    try:
        server = _start(port)
    except Exception:
        log.warning("ELI's local server could not be started", exc_info=True)
        return None, None
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline and not running(port):
        time.sleep(0.25)
    return (port if running(port) else None), server


def keep_for_products() -> None:
    """Answer the installed bundles that reach ELI over its server, from now until ELI closes or `give_way`.
    On a thread of its own: finding them reads folders, and the server takes a moment to start."""
    def hold() -> None:
        from eli.bundles import discover, needs_server

        with _held_lock:
            if _held or not any(map(needs_server, discover().values())):
                return
            port, server = start()
            if server is not None:
                _held.append(server)
                log.info("ELI's installed products reach it on port %s, from this computer only", port)

    threading.Thread(target=hold, name="eli-serve-products", daemon=True).start()


def give_way(wait_seconds: float = START_SECONDS) -> None:
    """Stop the server held for the products and wait until its port is free: the user's own (the phone's) takes its place."""
    from eli.runtime.server_util import port_in_use

    with _held_lock:
        while _held:
            server = _held.pop()
            server.should_exit = server.force_exit = True
            until = time.monotonic() + wait_seconds
            while port_in_use(server.config.port) and time.monotonic() < until:
                time.sleep(0.05)


@contextlib.contextmanager
def serving() -> Iterator[int | None]:
    """ELI's local server for as long as the block runs."""
    port, server = start()
    try:
        yield port
    finally:
        if server is not None:
            server.should_exit = True
