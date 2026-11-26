"""Load the platform integration declared by this copy of Orrery."""
from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from threading import Lock
from types import ModuleType
import tomllib
from typing import Protocol, cast


_LOAD_LOCK = Lock()


class Integration(Protocol):
    def launcher(self): ...

    def launch_script(self, name: str) -> tuple[str, Path]: ...

    def version_module(self) -> ModuleType: ...

    def test_support_module(self) -> ModuleType: ...

    def llm_pin(self) -> tuple[str, str] | None: ...

    def not_stores(self) -> dict[str, str]: ...

    def publication_manifest(self, data_dir: Path) -> Path: ...

    def mcp_subject(self, headers: Mapping[str, str]) -> str | None: ...

    def mcp_refusal(self) -> str: ...

    def org_document(self, path: Path, default): ...

    def recorded_model_key(self, model: str | None) -> str | None: ...

    def page_url(self, kind: str, **values: str) -> str: ...

    def routes(self, app, *, repo: Path, state_dir: Path, who): ...


def configured_pin(repo: Path) -> tuple[str, str] | None:
    """The model this installation's integration pins for every request; none without an integration."""
    integration = find_integration(repo)
    return integration.llm_pin() if integration is not None else None


@cache
def find_integration(repo: Path) -> Integration | None:
    manifests = sorted(repo.glob("integrations/*/integration.toml"))
    if not manifests:
        return None
    if len(manifests) != 1:
        raise ValueError("Orrery can load one platform integration at a time.")
    manifest, = manifests
    with manifest.open("rb") as stream:
        config = tomllib.load(stream)
    package = config.get("module")
    if not isinstance(package, str) or not package.isidentifier():
        raise ValueError("The platform integration must name its Python package in integration.toml.")
    start = manifest.parent / package / "__init__.py"
    if not start.is_file():
        raise ValueError(f"The platform integration package {package!r} is missing.")
    identity = sha256(str(start.resolve()).encode()).hexdigest()
    name = f"_orrery_platform_{identity}"
    with _LOAD_LOCK:
        module = sys.modules.get(name)
        if module is None:
            spec = spec_from_file_location(name, start, submodule_search_locations=[str(start.parent)])
            if spec is None or spec.loader is None:
                raise ValueError(f"Orrery could not load platform integration {package!r}.")
            module = module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            except BaseException:
                sys.modules.pop(name, None)
                raise
    return cast(Integration, module)
