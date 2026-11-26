"""Pseudonymization floors for ordinary Gateway search and disclosure requests."""
from collections.abc import Mapping


def pseudonymization_minimum(readiness: Mapping | None) -> str | None:
    """Request standard unless the organization's allowed choice is as written."""
    value = readiness.get("pseudonymization") if isinstance(readiness, Mapping) else None
    settings = value if isinstance(value, Mapping) else {}
    chosen = settings.get("organization_preset")
    if settings.get("below_minimum"):
        installation = settings.get("installation")
        chosen = installation.get("organization_minimum") if isinstance(installation, Mapping) else None
    return None if chosen in ("off", "audit") else "standard"
