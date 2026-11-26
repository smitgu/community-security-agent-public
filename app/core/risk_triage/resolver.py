"""Adapters from names, hosts and addresses to known entities (e.g. the globe's catalog)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Resolver:
    address: Callable[[str], str | None]
    host: Callable[[str], str | None]
    text: Callable[[str], list[str]]
    category: Callable[[str], str | None]
    name: Callable[[str], str]
