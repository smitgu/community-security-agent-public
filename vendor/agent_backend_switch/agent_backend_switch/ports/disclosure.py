"""Text preparation by an explicitly chosen disclosure provider."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from . import Principal


@dataclass(frozen=True)
class Term:
    value: str
    type: str


@dataclass(frozen=True)
class Pattern:
    type: str
    regex: str


@dataclass(frozen=True)
class DisclosureRequest:
    """When ``settings_terms`` is true, also use the organization's dictionaries held by the backend."""

    texts: dict[str, str]
    modes: dict[str, str]
    default_mode: str
    patterns: tuple[Pattern, ...]
    terms: tuple[Term, ...]
    keep: frozenset[str]
    mapping: dict | None
    settings_terms: bool = False


@dataclass(frozen=True)
class Prepared:
    texts: dict[str, str]
    replacements: tuple[dict, ...]
    masked: tuple[dict, ...]
    mapping: dict | None
    notice: str


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    implementation: str
    note: str
    does_not_look_for: tuple[str, ...]


class DisclosureUnavailable(RuntimeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


@runtime_checkable
class Disclosure(Protocol):
    def prepare(self, who: Principal, request: DisclosureRequest) -> Prepared: ...
    def describe(self) -> ProviderInfo: ...
