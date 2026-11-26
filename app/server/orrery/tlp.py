"""The Traffic Light Protocol (TLP 2.0, FIRST) labels Orrery accepts, checked in one place.

Every TLP that reaches Orrery's server (a share draft, a need, a provider's result, an uploaded report, a
change the team makes to a draft) is read with ``parse`` or ``require``: one of the five TLP 2.0 labels, in
any case, with or without the ``TLP:`` prefix. Anything else is refused, never guessed. Who each label
reaches is decided by ``commons.audience_policy``.
"""
from __future__ import annotations

from fastapi import HTTPException

LEVELS = ("CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED")  # from least to most restricted
OPEN = ("CLEAR", "GREEN")  # every member of the community


def parse(value, default: str | None = None) -> str:
    """The TLP 2.0 label ``value`` names; ``default`` when it is empty. Raises ValueError otherwise."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is None:
            raise ValueError("a TLP is required")
        return parse(default)
    if not isinstance(value, str):
        raise ValueError(f"not a TLP 2.0 label: {value!r}")
    v = value.strip().upper()
    v = v.removeprefix("TLP:").strip()
    if v not in LEVELS:
        raise ValueError(f"not a TLP 2.0 label: {value!r} (one of {', '.join(LEVELS)})")
    return v


def require(value, default: str | None = None, what: str = "tlp") -> str:
    """``parse`` for a request: a value that is not a TLP 2.0 label is refused with 400."""
    try:
        return parse(value, default)
    except ValueError as e:
        raise HTTPException(400, f"{what}: {e}") from None


def rank(value) -> int:
    """Position from least (CLEAR) to most (RED) restricted. Empty counts as CLEAR (the default of a record);
    a value that is not a label counts as RED, so a mistake is never shared more widely than meant."""
    if value is None or value == "":
        return 0
    try:
        return LEVELS.index(parse(value))
    except ValueError:
        return LEVELS.index("RED")


def level(value) -> str:
    """The label ``value`` counts as (see ``rank``)."""
    return LEVELS[rank(value)]


def need_to_know(value) -> bool:
    """AMBER and above: shared only with the organizations it concerns, not with every member."""
    return rank(value) >= LEVELS.index("AMBER")


def named_only(value) -> bool:
    """AMBER+STRICT and RED: shared only with its named recipients."""
    return rank(value) >= LEVELS.index("AMBER+STRICT")


def strictest(values, default: str = "CLEAR") -> str:
    """The most restricted of ``values`` (``default`` when there are none)."""
    vals = list(values)
    return max((level(v) for v in vals), key=LEVELS.index) if vals else level(default)
