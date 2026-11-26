"""The app carries the exact reviewed middleware source recorded with its bundle."""
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path("vendor") / "agent_backend_switch"  # BUNDLE.json beside the agent_backend_switch package


def test_the_bundled_middleware_matches_its_record():
    record = ROOT / BUNDLE / "BUNDLE.json"
    assert record.is_file(), "Orrery must record its bundled middleware revision and file hashes"
    from agent_backend_switch import API_VERSION, check_bundle

    assert API_VERSION == 1
    assert check_bundle(ROOT / BUNDLE) == []
    assert (ROOT / BUNDLE / "agent_backend_switch" / "__init__.py").is_file()
    bundle = json.loads(record.read_text(encoding="utf-8"))
    assert bundle["commit"] == "e872fb1affb4b8380b069d3ac2df71bb56a2fff5"


def test_the_recorded_bundle_survives_a_checkout_with_crlf_defaults(tmp_path):
    from agent_backend_switch import check_bundle

    source, exported = tmp_path / "repository", tmp_path / "checkout"
    source.mkdir()
    bundle = json.loads((ROOT / BUNDLE / "BUNDLE.json").read_text(encoding="utf-8"))
    for relative in ["BUNDLE.json", *bundle["files_sha256"]]:
        target = source / BUNDLE / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / BUNDLE / relative, target)
    attributes = ROOT / ".gitattributes"
    if attributes.is_file():
        shutil.copyfile(attributes, source / ".gitattributes")
    for arguments in (["init", "--quiet"], ["-c", "core.autocrlf=true", "add", "."],
                      ["-c", "core.autocrlf=true", "checkout-index", "--all", "--prefix=" + exported.as_posix() + "/"]):
        completed = subprocess.run(["git", *arguments], cwd=source, capture_output=True, text=True, check=False)
        assert completed.returncode == 0, completed.stderr
    assert check_bundle(exported / BUNDLE) == []
