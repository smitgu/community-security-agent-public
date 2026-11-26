"""The one definition of the extension namespace (D-A10): the root of the A2A extension URIs and the prefix of the
`_meta` keys built from it. Every URI and key is built and read here. An earlier root stays readable until the
release named beside it.
"""

from collections.abc import Iterable

ROOT = "https://github.com/CyberSMART-GenAI-project/agent-backend-switch/ext"
META_PREFIX = "io.github.cybersmart-genai-project"
ACCEPTED_ROOTS: tuple[tuple[str, str, str], ...] = ()
NAMES = frozenset({"handling", "pseudonymization", "task-handle", "model", "progress", "outcome", "pause", "run",
                   "readiness"})


META_NAMES = NAMES | {"named-agent"}


def uri(name: str, root: str | None = None) -> str:
    if name not in NAMES:
        raise ValueError(f"Unknown extension: {name}")
    return f"{ROOT if root is None else root}/{name}/v1"


def meta_key(name: str, prefix: str | None = None) -> str:
    if name not in META_NAMES:
        raise ValueError(f"Unknown extension: {name}")
    return f"{META_PREFIX if prefix is None else prefix}/{name}-v1"


def roots() -> tuple[str, ...]:
    return (ROOT,) + tuple(root for root, _prefix, _release in ACCEPTED_ROOTS)


def meta_keys(name: str) -> tuple[str, ...]:
    return (meta_key(name),) + tuple(meta_key(name, prefix) for _root, prefix, _release in ACCEPTED_ROOTS)


def _matching_extension(key: str) -> tuple[str, str] | None:
    for root in roots():
        for name in NAMES:
            if key == uri(name, root):
                return name, root
    for prefix in (META_PREFIX,) + tuple(prefix for _root, prefix, _release in ACCEPTED_ROOTS):
        for name in META_NAMES:
            if key == meta_key(name, prefix):
                return name, prefix
    return None


def name_of(key: str) -> str | None:
    matched = _matching_extension(key)
    return matched[0] if matched is not None else None


def root_of(key: str) -> str | None:
    matched = _matching_extension(key)
    return matched[1] if matched is not None else None


def choose_root(card_uris: Iterable[str]) -> str | None:
    declared = {root_of(key) for key in card_uris if name_of(key) is not None}
    return next((root for root in roots() if root in declared), None)
