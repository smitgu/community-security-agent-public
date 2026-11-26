"""A manifest, lockfile or Compose file that cannot be parsed is said, with why, never skipped: its packages and
containers are then neither listed nor matched, and what the agent reads (``inventory``), the organization's screen
and the upgrade patch say which file it was, so nothing is taken as absent for want of being read."""
from __future__ import annotations

import sys
from pathlib import Path

from risk_triage import extract_org, match
from risk_triage.tools import Shared, Workspace, context, inventory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "server"))

from orrery import actions  # noqa: E402
from test_trial_files import ALPHA, SESSION, local  # noqa: E402,F401

BROKEN = {
    "web/package.json": '{"dependencies": {"lodash": "^4.17.0"}}',
    "web/package-lock.json": '{"packages": {"node_modules/lodash": ',  # cut short
    "api/package.json": '["lodash"]',
    "api/compose.yaml": "- web\n",
    "deploy/docker-compose.yml": "services:\n  web: [\n",
}


def test_what_cannot_be_parsed_is_listed_with_why():
    f = extract_org.extract(BROKEN)
    why = {u["file"]: u["why"] for u in f.unparsed}
    assert set(why) == {"web/package-lock.json", "api/package.json", "api/compose.yaml", "deploy/docker-compose.yml"}
    assert why["web/package-lock.json"].startswith("not JSON: ")
    assert why["api/package.json"] == "not a JSON object (an array)"
    assert why["api/compose.yaml"] == "not a YAML mapping (an array)"
    assert why["deploy/docker-compose.yml"].startswith("not YAML: ")
    # the package.json beside the lockfile that was not read still counts, by its declared range alone
    assert [(p.name, p.version, p.spec, p.locked) for p in f.packages] == [("lodash", None, "^4.17.0", False)]
    assert f.services == {}


def test_a_manifest_of_the_wrong_shape_is_said_not_a_crash():
    f = extract_org.extract({
        "a/package.json": '{"dependencies": ["lodash"], "devDependencies": {"vitest": 5, "jsdom": "28.1.0"}}',
        "b/package-lock.json": '{"packages": ["node_modules/lodash"]}',
        "c/compose.yaml": "services:\n  web: just a string\n",
    })
    why = {(u["file"], u["why"]) for u in f.unparsed}
    assert ("a/package.json", "dependencies is not a JSON object") in why
    assert ("a/package.json", "devDependencies.vitest: its version is not a string") in why
    assert any(w[0] == "b/package-lock.json" and w[1].startswith("not an npm lockfile: ") for w in why)
    assert any(w[0] == "c/compose.yaml" and w[1].startswith("not a Compose file: ") for w in why)
    assert [(p.name, p.version) for p in f.packages] == [("jsdom", "28.1.0")]  # what was readable is still read


def test_an_sbom_that_is_not_a_json_object_is_said_not_skipped():
    f = extract_org.extract({"bom.json": "[]"})
    assert f.sbom_unmatched == [{"component": "(the whole SBOM)", "file": "bom.json", "why": "not a JSON object (an array)"}]


def test_the_inventory_says_which_files_were_not_parsed_and_matching_goes_without_them():
    ws = Workspace(BROKEN, lambda a: None, lambda h: None, lambda t: [], lambda c: None, lambda c: c)
    inv = inventory(context(ws, Shared([], lambda pk: [])))
    assert {u["file"] for u in inv["files_not_parsed"]} == {u["file"] for u in ws.facts.unparsed}
    # without the lockfile, an advisory matches the declared range only
    m = match.inventory("o1", ws.facts, {})
    assert [(p.name, p.locked) for p in m.packages] == [("lodash", False)]


def test_the_upgrade_patch_says_which_lockfile_it_could_not_change():
    out = actions.upgrade_patch(BROKEN, ["lodash"], "4.17.21")
    assert out["files"] == ["web/package.json"]
    assert "web/package-lock.json was not changed: not JSON: " in out["note"]
    assert "Regenerate the lockfile with `npm install`" in out["note"]
    alone = actions.upgrade_patch({"web/package-lock.json": "{"}, ["lodash"], "4.17.21")
    assert alone["files"] == [] and "web/package-lock.json was not changed: not JSON: " in alone["note"]
    assert "No manifest in the upload declares lodash" not in alone["note"]


def test_the_organizations_screen_names_each_file_not_parsed(local):
    """New advisories are matched without a model, and so without what could not be parsed: the organization's own
    screen names each such file with why (``filesNotParsed``), as its files were last read, not only its agent."""
    from orrery.identity import CURRENT

    state, browser = local
    endpoint = f"/api/orgs/{ALPHA}"
    # the files that are not parsed alone: a package they name would be matched by the other tests' advisories
    files = {path: text for path, text in BROKEN.items() if path != "web/package.json"}
    token = CURRENT.set(state.sys.person(SESSION))
    try:
        state.orgs.add_files(ALPHA, [(path, text.encode()) for path, text in files.items()])
        assert set(state.orgs.read_files(ALPHA)) == set(files)
        response = browser.get(endpoint)
        assert response.status_code == 200, response.text
        said = response.json()["filesNotParsed"]
        assert sorted((row["file"], row["why"]) for row in said) == sorted(
            (row["file"], row["why"]) for row in extract_org.extract(files).unparsed)
        assert {row["file"] for row in said} == {"web/package-lock.json", "api/package.json", "api/compose.yaml",
                                                "deploy/docker-compose.yml"}
        state.orgs.add_files(ALPHA, [("web/package-lock.json", b'{"packages": {}}'), ("api/package.json", b"{}"),
                                     ("api/compose.yaml", b"services: {}\n"), ("deploy/docker-compose.yml", b"services: {}\n")])
        state.orgs.read_files(ALPHA)
        assert browser.get(endpoint).json()["filesNotParsed"] == []
    finally:
        CURRENT.reset(token)
