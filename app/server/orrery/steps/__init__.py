"""What Orrery stores, each store with the numbered steps that bring it up to date when Orrery is updated
(``data_steps.py``; docs/SETUP.md, *Updating keeps your data*). A store's steps are the files in the folder of its
name here, from ``0001_baseline.py``: its format in Orrery 0.2.0 (2026-10-21), when the steps began. Adding one:
docs/notes/adding-a-data-step.md (tests/test_stored_shapes.py fails when a store's shape changes without one).
Standard library only: start.py and the setup scripts bring the data up to date before they read or write it, as the
server does before it serves (``bring_up_to_date``); the server then serves it until it ends (``serve``), so that a
newer Orrery started meanwhile changes nothing.

Files under Orrery's data directory (``ORRERY_DATA_DIR``, ``.data`` by default, or an existing legacy ``demo/.data``), a store each (``STORES``):

- ``community``: community.json, the community directory (members, needs, verifiers, findings, shared reports);
- ``orgs``: orgs/, each organization's workspace: its files' record (meta.json), analysis, incidents, conversations,
  profile, history, and the state of its graph on the platform (graph.json);
- ``registry``: registry/, the relationships, sources and trusted verifier registries, and each use of a relationship;
- ``history``: history.jsonl, the platform's own history;
- ``detections``: detections.jsonl, when each item was published, fetched, matched and triaged;
- ``reports``: reports/, the threat reports uploaded;
- ``documents``: documents/, the supplier VEX and STIX documents uploaded, as they came;
- ``race``: race/, the head-to-head runs, the shipped ones among them;
- ``identity``: identity/, Orrery's sign-in configuration (written by setup_identity.py), the demo's accounts, the
  service identities' secret files and Orrery's own secrets;
- ``cache``: cache/, the copies of the public sources and of the OSV advisories fetched (a step may remove them: they
  are fetched again).

Not stores (``NOT_STORES``): launcher records and folders registered by the platform integration.

Held on the platform: ``PUBLICATION``, the manifest of what Orrery published to its commons
(``provision.py``), which carries its own record of steps (applied when it is read, ``data_steps.upgrade_document``).
Everything else Orrery writes there is written again from the stores above: the shared records, search collections,
provenance graph, skills and tools at each publication, as the manifest records them (a step of ``publication`` that
drops what it records has the next publication write it again); an organization's graph after its analysis, as its
graph.json records it; an organization's files, which are its own bytes, with labels Orrery writes with each and never
reads back.
"""
from __future__ import annotations

from pathlib import Path

from .. import data_steps
from ..platform import find_integration

APP = "Orrery"
HERE = Path(__file__).resolve().parent


def _store(name: str, *paths: str) -> data_steps.Store:
    return data_steps.Store(name, HERE / name, paths)


STORES = (
    _store("community", "community.json"),
    _store("orgs", "orgs"),
    _store("registry", "registry"),
    _store("history", "history.jsonl"),
    _store("detections", "detections.jsonl"),
    _store("reports", "reports"),
    _store("documents", "documents"),
    _store("race", "race"),
    _store("identity", "identity"),
    _store("cache", "cache"),
)
PUBLICATION = _store("publication")
NOT_STORES = {  # in the data directory, by path
    "logs": "start.py's logs of the processes it starts, which Orrery never reads",
    "start": "what start.py installed, with its inputs' hashes: it installs again what it cannot tell",
    "trial": "a local trial's own data (agent_backend_switch: its mock records, models and harness settings), which "
             "a platform installation never opens (identity/backend.json)",
}
if integration := find_integration(HERE.parents[3]):
    NOT_STORES.update(integration.not_stores())


def bring_up_to_date(root: Path, say, warn=None, *, serve: bool = False) -> None:
    """Bring Orrery's data in ``root`` up to date (``data_steps.upgrade``), before anything reads or writes it; ``say``
    is given each line of what was done, ``warn`` (``say`` unless given) what is not as it should be. With ``serve``
    (the server, run.py), this process then serves the data until it ends: no other Orrery applies steps meanwhile.
    Raises ``data_steps.StepError``, with why and what to do, when it cannot be: then the data is as it was."""
    from ..private_files import private_dir

    folder = Path(root) / data_steps.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    try:  # the copy of a store taken before its steps run holds identity/'s secrets: its owner's only
        private_dir(folder)
    except OSError as e:
        (warn or say)(f"{folder} could not be made readable by its owner only ({e}): while a step runs, other "
                      "accounts on this machine may read the copy of the data it takes, Orrery's secrets among it")
    try:
        for line in data_steps.upgrade(root, STORES, app=APP, serve=serve):
            say(line)
    finally:  # identity/ made again (a step removed it, then failed) has the data folder's access: its owner's only
        if (Path(root) / "identity").is_dir():
            try:
                private_dir(Path(root) / "identity")
            except OSError as e:
                (warn or say)(f"{Path(root) / 'identity'} could not be made readable by its owner only ({e}): other "
                              "accounts on this machine may read Orrery's secrets in it")


def upgrade_document(doc: dict, where: str) -> tuple[dict, list[str]]:
    """The publication document ``doc`` as read (``where`` names it), brought up to date
    (``data_steps.upgrade_document``)."""
    return data_steps.upgrade_document(PUBLICATION, doc, app=APP, where=where)
