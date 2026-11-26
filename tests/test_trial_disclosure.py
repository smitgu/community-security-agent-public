"""TW12 first slice: the local trial's share preview is prepared by the bundle's Disclosure port (the real Mock
TrialDisclosure) through ``first_line.share_engine``, as the verified local actor; a provider that cannot prepare the
texts gives one refusal (``DisclosureRefused``) and nothing is shared."""
import json

import pytest

ALPHA, BETA = "tw12-alpha", "tw12-beta"
SESSION = {"sub": "local-trial-user", "org": ALPHA, "grant": None}
TEXT = "payout-signer on vault.corp mailed ops@alpha.example; password: hunter2"


@pytest.fixture
def local(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice, write
    from orrery import first_line, state
    from orrery.backend import TrialServices, open_ports, require_choice
    from orrery.identity import CURRENT

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    write(tmp_path / "identity", BackendChoice("none"))
    choice = require_choice(tmp_path)
    s = state.State(choice)
    s.orgs.ensure(ALPHA, "Alpha workspace")
    s.orgs.ensure(BETA, "Beta workspace")
    s.sys = s.orgs.sys = s.provisioner.sys = TrialServices(open_ports(
        s, choice, root=state.REPO, data_dir=tmp_path, mcp_url="http://127.0.0.1:8787/mcp/"))
    monkeypatch.setattr(first_line, "S", s)
    token = CURRENT.set(s.sys.person(SESSION))  # as _bind_trial_actor does for a signed-in request
    try:
        yield s
    finally:
        CURRENT.reset(token)
        s.sys.close()


def _preview(oid):
    from orrery import first_line
    from orrery import pseudonymize as ps
    from orrery import tlp as TLP

    return ps.outgoing({"summary": TEXT}, [ps.Term("payout-signer", "NAME", "your components")],
                       TLP.parse("GREEN", "AMBER"), engine=first_line.share_engine(oid))


def test_the_trial_preview_is_prepared_by_the_mock_disclosure_port(local):
    from agent_backend_switch.mock.disclosure import TrialDisclosure

    assert isinstance(local.sys.ports.disclosure, TrialDisclosure)
    description = TrialDisclosure().describe()
    o = _preview(ALPHA)
    assert o["view"]["summary"] == "[[NAME:1]] on [[HOST:1]] mailed [[PERSON:1]]; password: [[SECRET]]"
    assert o["engine"] == description.name and o["note"] == description.note
    assert o["warning"] == "The trial's provider does not look for names, places or other personal data."
    reps = {r["placeholder"]: r for r in o["replacements"]}
    assert reps["[[NAME:1]]"] == {"placeholder": "[[NAME:1]]", "type": "NAME", "value": "payout-signer",
                                  "source": "your components", "where": ["summary"]}
    assert reps["[[HOST:1]]"]["value"] == "vault.corp" and reps["[[PERSON:1]]"]["value"] == "ops@alpha.example"
    assert reps["[[SECRET]]"]["value"] == "removed (1 time); no copy is kept"
    assert "hunter2" not in json.dumps(o) and o["digest"] == _preview(ALPHA)["digest"]


def test_the_preview_keeps_package_coordinates_and_replaces_stored_paths(local):
    from orrery import first_line

    local.orgs.add_files(ALPHA, [
        ("gateway/package.json", b'{"dependencies":{"@solana/web3.js":"^1.95.4"}}'),
        ("monitor/go.mod", b"module example.test/monitor\nrequire gopkg.in/yaml.v3 v3.0.1\n"),
        ("docs/runbook.md", b"Use the team response procedure."),
    ])
    draft = {
        "kind": "advisory",
        "title": "Review @solana/web3.js",
        "summary": "Check @solana/web3.js, gopkg.in/yaml.v3 and org.yaml:snakeyaml:2.0. "
                   "The workspace note is docs/runbook.md:1. The draft also names untracked/archive.txt.",
        "tlp": "GREEN",
    }

    preview = first_line.share_outgoing(ALPHA, {"draft": draft, "trigger": {}})

    assert preview["view"]["title"] == draft["title"]
    shown = preview["view"]["summary"]
    for coordinate in ("@solana/web3.js", "gopkg.in/yaml.v3", "org.yaml:snakeyaml:2.0"):
        assert coordinate in shown
    assert "untracked/archive.txt" in shown
    assert "docs/runbook.md" not in shown and "[[FILE:" in shown
    assert {r["type"] for r in preview["replacements"]} == {"FILE"}


def test_a_provider_mask_is_listed_without_a_value_the_team_can_keep(local, monkeypatch):
    from agent_backend_switch.ports.disclosure import Prepared

    marker = "[[CREDENTIAL]]"
    prepared = Prepared(texts={"summary": f"Removed {marker}"}, replacements=(),
                        masked=({"marker": marker, "category": "CREDENTIAL", "count": 1, "texts": ["summary"]},),
                        mapping=None, notice="")
    monkeypatch.setattr(local.sys.ports.disclosure, "prepare", lambda _actor, _request: prepared)

    preview = _preview(ALPHA)

    assert preview["view"] == prepared.texts
    assert [(row["placeholder"], row["type"], row["value"]) for row in preview["replacements"]] == [
        (marker, "SECRET", "removed (1 time); no copy is kept"),
    ]


def test_a_provider_that_cannot_prepare_refuses_and_nothing_is_shared(local):
    from agent_backend_switch.ports.disclosure import DisclosureUnavailable, ProviderInfo
    from orrery.pseudonymize import DisclosureRefused

    with pytest.raises(DisclosureRefused) as other_org:  # the verified actor acts for ALPHA only
        _preview(BETA)
    assert "nothing is shared" in str(other_org.value)

    class Refusing:
        def describe(self):
            return ProviderInfo("the trial's provider", "test", "", ())

        def prepare(self, who, request):
            assert who.organization == ALPHA
            raise DisclosureUnavailable("internal reason 42")

    local.sys.ports.disclosure = Refusing()
    with pytest.raises(DisclosureRefused) as refused:
        _preview(ALPHA)
    e = refused.value
    assert str(e) == str(other_org.value)  # one refusal, whatever failed
    assert "internal reason 42" not in e.said_to(False) and "internal reason 42" in e.said_to(True)
