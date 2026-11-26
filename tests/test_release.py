"""Check that the changelog and package metadata agree on the release version."""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))

import risk_triage  # noqa: E402


def changelog() -> str:
    return (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def sections() -> list[str]:
    """The headings of CHANGELOG.md's version sections, in order: Unreleased, then the versions, newest first."""
    return re.findall(r"^## \[([^\]]+)\]", changelog(), re.MULTILINE)


def test_the_changelog_has_an_entry_for_this_version_below_unreleased():
    found = sections()
    with (ROOT / "pyproject.toml").open("rb") as metadata:
        version = tomllib.load(metadata)["project"]["version"]
    assert version == risk_triage.__version__  # one version: pyproject.toml's, which the package says too
    assert found[0] == "Unreleased"
    assert version in found, f"CHANGELOG.md has no section for {version} (pyproject.toml)"
    versions = [tuple(int(n) for n in v.split(".")) for v in found[1:]]
    assert versions == sorted(versions, reverse=True) and len(set(versions)) == len(versions)
    assert versions[0] == tuple(int(n) for n in version.split(".")), "the newest entry is not this version"
