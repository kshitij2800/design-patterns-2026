"""Dashboard WebSocket clients (Phase 12). Browsers only: no device ever connects here."""
from __future__ import annotations
import asyncio
import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class DashboardSocket(Protocol):
    """The two methods we use from Starlette's WebSocket (keeps FastAPI out of this layer)."""

    async def accept(self) -> None: ...
    async def send_json(self, data: Any) -> None: ...


class ConnectionManager:
    """Keeps the open dashboard sockets and sends one JSON message to all of them.

    Bus handlers run in worker threads (sync routes, the sampler's to_thread, the MQTT
    thread). They call publish(), which hands the message to the event loop that owns
    the sockets; the actual send happens there.
    """

    def __init__(self) -> None:
        self._sockets: set[DashboardSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def count(self) -> int:
        return len(self._sockets)

    async def connect(self, ws: DashboardSocket) -> None:
        await ws.accept()
        self.bind_loop(asyncio.get_running_loop())
        self._sockets.add(ws)

    def disconnect(self, ws: DashboardSocket) -> None:
        self._sockets.discard(ws)

    async def broadcast(self, message: dict) -> None:
        for ws in list(self._sockets):
            try:
                await ws.send_json(message)
            except Exception:                        # closed tab, dropped network
                self.disconnect(ws)

    def publish(self, message: dict) -> None:
        """Thread-safe: schedule a broadcast on the sockets' loop. No clients -> no-op."""
        loop = self._loop
        if not self._sockets or loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast(message), loop)
        except RuntimeError:                         # loop shutting down
            logger.debug("Dropped realtime message %s", message.get("type"))


# One manager for the whole process: every EventBus forwards into it.
dashboard_connections = ConnectionManager()
