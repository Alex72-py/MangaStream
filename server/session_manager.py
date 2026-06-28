"""
session_manager.py
------------------
WebSocket-bound session lifecycle with auto-cleanup.

Each browser tab gets a UUID session ID.  Sessions are destroyed on:
  * WebSocket disconnect (tab close / navigation)
  * Inactivity timeout (default 15 min, configurable)
  * Explicit close from client

The cleanup loop runs every 60 s so the max overrun is 1 minute.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("mangastream.sessions")


@dataclass
class Session:
    id: str
    websocket: Any                        # starlette/fastapi WebSocket
    created_at: float = field(default_factory=time.monotonic)
    last_active: float = field(default_factory=time.monotonic)
    in_flight: int = 0                    # images currently being processed
    config: dict = field(default_factory=dict)

    def touch(self) -> None:
        self.last_active = time.monotonic()

    def is_expired(self, timeout: float) -> bool:
        return (time.monotonic() - self.last_active) > timeout


class SessionManager:
    """Track WebSocket connections. Auto-cleanup inactive sessions."""

    MAX_IN_FLIGHT = 3   # Termux RAM guard

    def __init__(self, inactivity_timeout: int = 900) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = asyncio.Lock()
        self.timeout = float(inactivity_timeout)
        self._cleanup_task: asyncio.Task | None = None

    # ------------------------------------------------------------------
    async def start(self) -> None:
        """Start background cleanup loop (call once on server startup)."""
        self._cleanup_task = asyncio.create_task(self._cleanup_loop())
        logger.info("Session manager started (timeout=%ds)", int(self.timeout))

    async def stop(self) -> None:
        if self._cleanup_task:
            self._cleanup_task.cancel()

    # ------------------------------------------------------------------
    async def create(self, session_id: str, websocket: Any) -> Session:
        async with self._lock:
            session = Session(id=session_id, websocket=websocket)
            self._sessions[session_id] = session
            logger.info("Session created: %s  (total=%d)", session_id, len(self._sessions))
            return session

    async def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    async def heartbeat(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session:
            session.touch()

    async def destroy(self, session_id: str) -> None:
        async with self._lock:
            session = self._sessions.pop(session_id, None)
            if session:
                try:
                    await session.websocket.close()
                except Exception:
                    pass
                logger.info(
                    "Session destroyed: %s  (remaining=%d)",
                    session_id,
                    len(self._sessions),
                )

    # ------------------------------------------------------------------
    async def acquire_slot(self, session_id: str) -> bool:
        """Try to claim one in-flight slot.  Returns False if at capacity."""
        session = self._sessions.get(session_id)
        if not session:
            return False
        if session.in_flight >= self.MAX_IN_FLIGHT:
            return False
        session.in_flight += 1
        session.touch()
        return True

    async def release_slot(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session and session.in_flight > 0:
            session.in_flight -= 1

    # ------------------------------------------------------------------
    async def _cleanup_loop(self) -> None:
        while True:
            await asyncio.sleep(60)
            expired = [
                sid
                for sid, s in list(self._sessions.items())
                if s.is_expired(self.timeout)
            ]
            for sid in expired:
                logger.info("Auto-expiring idle session: %s", sid)
                await self.destroy(sid)

    # ------------------------------------------------------------------
    @property
    def count(self) -> int:
        return len(self._sessions)
