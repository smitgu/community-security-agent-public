"""Versioned interfaces shared by applications and backend adapters."""
from __future__ import annotations
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

PORT_MAJORS = {name: 1 for name in ("agent", "identity", "records", "knowledge", "disclosure", "models")}


@dataclass(frozen=True)
class Principal:
    kind: Literal["person", "service", "cli"]
    subject: str
    organization: str | None
    name: str
    token: Callable[[], str] | None = None


class NotAvailable(RuntimeError):
    def __init__(self, port: str, reason: str, details: Mapping[str, object] | None = None):
        self.port, self.reason = port, reason
        self.details = {} if details is None else dict(details)
        super().__init__(reason)


class Unavailable:
    def __init__(self, port: str, reason: str):
        self.port, self.reason = port, reason

    def __getattr__(self, name):
        def unavailable(*args, **kwargs):
            raise NotAvailable(self.port, self.reason)
        return unavailable


class Conflict(RuntimeError):
    def __init__(self, current_etag: str | None, detail: str | None = None):
        self.current_etag = current_etag
        super().__init__(detail if detail is not None else "The record changed; read its current revision.")


class VersionConflict(RuntimeError):
    def __init__(self, current):
        self.current = current
        super().__init__("The settings changed; read their current version.")


class TooLarge(ValueError):
    def __init__(self, limit: int):
        self.limit = limit
        super().__init__(f"The settings document exceeds {limit} bytes.")


class Refused(RuntimeError):
    def __init__(self, status: int, code: str, message: str, details: Mapping[str, object] | None = None):
        self.status, self.code, self.message = status, code, message
        self.details = {} if details is None else dict(details)
        super().__init__(message)
