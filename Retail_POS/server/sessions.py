"""In-memory bearer sessions with idle and absolute expiry for the central API."""
from __future__ import annotations

import secrets
import threading
import time

SESSION_IDLE_SECONDS = 8 * 60 * 60      # sign out after 8 hours without activity
SESSION_MAX_SECONDS = 24 * 60 * 60      # and never keep a token longer than a day


class SessionStore:
    def __init__(self, idle_seconds=SESSION_IDLE_SECONDS, max_seconds=SESSION_MAX_SECONDS, clock=time.monotonic):
        self.idle_seconds = idle_seconds
        self.max_seconds = max_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}

    def create(self, user: dict) -> str:
        token = secrets.token_urlsafe(36)
        now = self._clock()
        with self._lock:
            self._purge(now)
            self._sessions[token] = {"user": dict(user), "created": now, "seen": now}
        return token

    def get(self, token: str) -> dict | None:
        """Return the session's user and refresh its idle timer, or None if missing/expired."""
        now = self._clock()
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return None
            if self._expired(session, now):
                del self._sessions[token]
                return None
            session["seen"] = now
            return dict(session["user"])

    def update_user(self, token: str, user: dict) -> None:
        with self._lock:
            if token in self._sessions:
                self._sessions[token]["user"] = dict(user)

    def revoke(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)

    def revoke_user(self, user_id: int, *, keep: str | None = None) -> None:
        with self._lock:
            for token in [t for t, s in self._sessions.items() if s["user"].get("id") == user_id and t != keep]:
                del self._sessions[token]

    def _expired(self, session, now):
        return now - session["seen"] > self.idle_seconds or now - session["created"] > self.max_seconds

    def _purge(self, now):
        for token in [t for t, s in self._sessions.items() if self._expired(s, now)]:
            del self._sessions[token]
