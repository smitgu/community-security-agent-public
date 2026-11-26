"""Orrery's pending sign-ins and signed-in browser sessions."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from collections.abc import Callable

log = logging.getLogger("orrery.sign_in")
CALLBACK = "/api/auth/callback"

class Sessions:
    """Signed-in browsers (in memory: a restart asks to sign in again) and pending sign-ins. ``ended(session)`` is
    called for each session that ends here (signed out or expired), so that its grant ends with it; a session whose
    grant ended elsewhere (its Keycloak session ended: ``end_grants``) is not. Whatever watches a session (an open live
    stream: ``watch``) is told as it ends, however it ends, so that it ends at once too."""

    TTL = 10 * 3600
    PENDING_TTL = 600

    def __init__(self, ended: Callable[[dict], None] | None = None) -> None:
        self._s: dict[str, dict] = {}
        self._pending: dict[str, dict] = {}
        self._watchers: dict[str, set[Callable[[], None]]] = {}  # session id -> what is told when it ends
        self._ended: dict[str, tuple[str, float]] = {}  # session id -> why it ended elsewhere, and when (``ended_why``)
        # this server's own: each session id starts with it, so a cookie from before a restart is told (``restarted``)
        self.instance = secrets.token_urlsafe(6)
        self.lock = threading.Lock()
        self.ended = ended or (lambda session: None)

    def watch(self, sid: str | None, told: Callable[[], None]) -> Callable[[], None]:
        """Call ``told()`` (from whatever thread ends it) when the session ``sid`` ends; returns what stops watching.
        A session that is not there now is told at once."""
        with self.lock:
            here = bool(sid) and sid in self._s
            if here:
                self._watchers.setdefault(sid, set()).add(told)
        if not here:
            told()

        def unwatch() -> None:
            with self.lock:
                left = self._watchers.get(sid or "")
                if left is not None:
                    left.discard(told)
                    if not left:
                        self._watchers.pop(sid, None)

        return unwatch

    def _tell(self, sids) -> None:
        """Tell what watches each of ``sids`` that it ended (the lock not held: a watcher may call back)."""
        with self.lock:
            told = [w for sid in sids for w in self._watchers.pop(sid, ())]
        for w in told:
            try:
                w()
            except Exception as e:  # noqa: BLE001 - one watcher's failure ends no other session's watch
                log.warning("what watched an ended session was not told: %s: %s", type(e).__name__, e)

    def begin(self, next_path: str = "/", **extra) -> tuple[str, str, str]:
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        with self.lock:
            now = time.time()
            self._pending = {k: v for k, v in self._pending.items() if now - v["ts"] < self.PENDING_TTL}
            self._pending[state] = {"nonce": nonce, "verifier": verifier, "ts": now, "next": next_path, **extra}
        return state, nonce, verifier

    def pending(self, state: str) -> dict | None:
        with self.lock:
            p = self._pending.pop(state, None)
        return p if p and time.time() - p["ts"] < self.PENDING_TTL else None

    def create(self, info: dict) -> tuple[str, dict]:
        sid = f"{self.instance}.{secrets.token_urlsafe(32)}"
        s = {**info, "csrf": secrets.token_urlsafe(24), "ts": time.time()}
        with self.lock:
            self._s[sid] = s
        return sid, s

    def get(self, sid: str | None) -> dict | None:
        if not sid:
            return None
        with self.lock:
            now = time.time()
            gone = {k: self._s.pop(k) for k, v in list(self._s.items()) if now - v["ts"] > self.TTL}
            s = self._s.get(sid)
        self._tell(gone)
        for x in gone.values():
            self.ended(x)
        return s

    def drop(self, sid: str | None) -> dict | None:
        with self.lock:
            s = self._s.pop(sid or "", None)
        if s is not None:
            self._tell([sid])
            self.ended(s)
        return s

    def end_grants(self, grants: set[str], why: str) -> list[dict]:
        """End here every session whose grant is one of ``grants``, which ended elsewhere (their Keycloak session ended
        at Keycloak: ``Tokens.ended_at_keycloak``), for ``why``, which each one's browser is told when it asks
        (``ended_why``, for as long as a session lasts), and tell what watches them; ``ended`` is not called, since
        nothing of them is left to revoke. Returns the sessions ended."""
        now = time.time()
        with self.lock:
            gone = {k: self._s.pop(k) for k, v in list(self._s.items()) if v.get("grant") in grants}
            self._ended = {k: v for k, v in self._ended.items() if now - v[1] <= self.TTL}
            self._ended.update({k: (why, now) for k in gone})
        self._tell(gone)
        return list(gone.values())

    def restarted(self, sid: str | None) -> bool:
        """Whether ``sid`` is a session an earlier run of this server made: a restart ended it (sessions are kept in
        memory only)."""
        head, dot, _ = (sid or "").partition(".")
        with self.lock:
            known = (sid or "") in self._s
        return bool(dot) and head != self.instance and not known

    def ended_why(self, sid: str | None) -> str | None:
        """Why the session ``sid`` ended elsewhere (``end_grants``), while a session would last; else None."""
        with self.lock:
            hit = self._ended.get(sid or "")
        return hit[0] if hit and time.time() - hit[1] <= self.TTL else None
