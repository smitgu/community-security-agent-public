"""Model readiness, available choices and the person's selected model."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from . import Principal


@dataclass(frozen=True)
class ModelChoice:
    id: str
    label: str
    ready: bool
    problem: str | None
    local: bool


@dataclass(frozen=True)
class ModelList:
    """Available choices and selection; on the platform, ``pinned`` defaults to ``False``."""

    chosen: str
    choices: tuple[ModelChoice, ...]
    pinned: bool = False


@runtime_checkable
class Models(Protocol):
    def readiness(self, who: Principal, model: str | None = None) -> dict: ...
    def models(self, who: Principal) -> ModelList: ...
    def choose_model(self, who: Principal, model: str) -> None: ...
    def optional_model(self, who: Principal, name: str) -> dict: ...
    def add_optional_model(self, who: Principal, name: str) -> dict: ...
