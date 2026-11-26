"""An organization's files live in its own storage namespace: stored and read as the member acting for it (who
that is at each call: ``OrgStore(actor=...)``), cached in memory, never written to Orrery's disk. Its workspace is
made the first time a member acts for it."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

import pytest  # noqa: E402

from orrery.store import OrgStore  # noqa: E402


class FakeBackend:
    def __init__(self, refuse: str = ""):
        self.records: dict[tuple[str, str], bytes] = {}
        self.downloads = 0
        self.refuse = refuse

    def upload(self, who, path, data, content_type, metadata):
        if path == self.refuse:
            raise RuntimeError("not signed in")
        key = "orrery-" + path.replace("/", "__")
        # Orrery's own labels: never one of the backend's names on a file's record (it would refuse the upload)
        assert not {"kind", "source", "name", "checksum", "content_type"} & set(metadata), metadata
        old = self.records.get((who.split("@")[1], key))
        self.records[(who.split("@")[1], key)] = data  # the organization's namespace, whoever of it writes
        return {"record_key": key, "namespace": "org:" + who.split("@")[1],
                "result": "created" if old is None else "unchanged" if old == data else "revised"}

    def record_content(self, who, key):
        self.downloads += 1
        return self.records[(who.split("@")[1], key)]


def member(name):
    return lambda oid: f"{name}@{oid}"


def test_files_are_stored_and_read_as_the_member_acting_for_the_organization(tmp_path):
    fake = FakeBackend()
    store = OrgStore(tmp_path, fake, member("alice"))
    meta = store.ensure("acme", "Acme")
    assert meta["id"] == "acme" and store.ensure("acme", "Acme Corp")["name"] == "Acme Corp"  # the backend's name
    assert store.add_files(meta["id"], [("src/a.py", b"print(1)\n"), ("../evil", b"x"), ("node_modules/x.js", b"x")]) == ["src/a.py"]
    assert ("acme", "orrery-src__a.py") in fake.records
    assert store.meta("acme").read()["storage"]["src/a.py"]["namespace"] == "org:acme"
    assert not (tmp_path / "orgs" / meta["id"] / "files").exists()  # nothing on Orrery's disk
    assert store.read_files(meta["id"]) == {"src/a.py": "print(1)\n"} and fake.downloads == 0  # read from memory
    after_restart = OrgStore(tmp_path, fake, member("bob"))  # another member reads it
    assert after_restart.raw(meta["id"], "src/a.py") == b"print(1)\n" and fake.downloads == 1
    assert after_restart.raw(meta["id"], "src/a.py") == b"print(1)\n" and fake.downloads == 1
    assert after_restart.raw(meta["id"], "missing.txt") is None


def test_a_file_the_backend_did_not_store_is_not_recorded(tmp_path):
    store = OrgStore(tmp_path, FakeBackend(refuse="b.txt"), member("alice"))
    meta = store.ensure("acme", "Acme")
    with pytest.raises(RuntimeError):
        store.add_files(meta["id"], [("a.txt", b"a"), ("b.txt", b"b")])
    assert store.meta(meta["id"]).read()["files"] == ["a.txt"]  # the one stored before the refusal stays


def test_two_uploads_at_once_keep_both_files_in_the_workspace(tmp_path):
    """Two members (or an upload and a URL) store files for one organization at the same time: both files stay in
    the workspace, read back after a restart. The second store waits for the first: the first upload to the backend
    gives it a second to write the workspace first (as it did when both read it, uploaded and wrote it back), and it
    has not."""
    import threading

    fake = FakeBackend()
    store = OrgStore(tmp_path, fake, member("alice"))
    store.ensure("acme", "Acme")
    first_uploading, second_done, overlapped = threading.Event(), threading.Event(), []
    real = fake.upload

    def upload(who, path, *rest):
        if path == "a.txt":
            first_uploading.set()
            overlapped.append(second_done.wait(timeout=1))
        return real(who, path, *rest)

    fake.upload = upload
    out = {}

    def second():
        first_uploading.wait(timeout=10)
        out["b"] = store.add_files("acme", [("b.txt", b"b\n")])
        second_done.set()

    t = threading.Thread(target=second)
    t.start()
    out["a"] = store.add_files("acme", [("a.txt", b"a\n")])
    t.join(timeout=10)
    assert out == {"a": ["a.txt"], "b": ["b.txt"]}
    meta = store.meta("acme").read()
    assert meta["files"] == ["a.txt", "b.txt"] and sorted(meta["storage"]) == ["a.txt", "b.txt"]
    assert overlapped == [False]  # the second store had not written the workspace while the first was uploading
    again = OrgStore(tmp_path, fake, member("bob"))  # a restart: nothing in memory
    assert again.read_files("acme") == {"a.txt": "a\n", "b.txt": "b\n"}


def test_what_else_changes_in_the_workspace_while_files_are_stored_is_kept(tmp_path):
    """the backend's new name for the organization, or the sample it is, set while its files are being stored, is
    not written back as it was."""
    fake = FakeBackend()
    store = OrgStore(tmp_path, fake, member("alice"))
    store.ensure("acme", "Acme")
    real = fake.upload

    def upload(*a):
        store.ensure("acme", "Acme Corp")
        store.meta("acme").update(lambda m: m.update(sample="kairos-pay"))
        return real(*a)

    fake.upload = upload
    assert store.add_files("acme", [("a.txt", b"a")]) == ["a.txt"]
    meta = store.meta("acme").read()
    assert (meta["name"], meta["sample"], meta["files"]) == ("Acme Corp", "kairos-pay", ["a.txt"])


def test_concurrent_changes_to_one_file_are_not_lost(tmp_path):
    """Handlers make a new JsonFile on every call: they still share one lock per file, and writers never
    share a temporary file, so concurrent read-modify-writes all land (also on Windows, where a file being
    replaced must not be open)."""
    import threading

    from orrery.store import JsonFile

    path = tmp_path / "doc.json"
    JsonFile(path, {}).write({"n": 0, "seen": []})
    errors = []

    def bump(i):
        try:
            for _ in range(20):
                JsonFile(path, {}).update(lambda d: (d.__setitem__("n", d["n"] + 1), d["seen"].append(i)))
                JsonFile(path, {}).read()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=bump, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    d = JsonFile(path, {}).read()
    assert d["n"] == 160 and len(d["seen"]) == 160
    assert not list(tmp_path.glob("*.tmp"))  # no temporary file left behind


def test_a_failed_change_writes_nothing(tmp_path):
    from orrery.store import JsonFile

    f = JsonFile(tmp_path / "doc.json", {"a": 1})

    def boom(d):
        d["a"] = 2
        raise ValueError("refused")

    with pytest.raises(ValueError):
        f.update(boom)
    assert f.read() == {"a": 1} and not (tmp_path / "doc.json").exists()


def test_the_same_file_again_adds_no_revision_and_a_changed_one_does(tmp_path):
    """Loading a sample again, or uploading the same file, uploads nothing (each upload is a revision the backend
    keeps); a changed file is uploaded."""
    fake = FakeBackend()
    uploads = []
    real = fake.upload
    fake.upload = lambda *a, **k: uploads.append(a[1]) or real(*a, **k)
    store = OrgStore(tmp_path, fake, member("alice"))
    oid = store.ensure("acme", "Acme")["id"]
    for _ in range(3):
        assert store.add_files(oid, [("src/a.py", b"print(1)\n")]) == ["src/a.py"]
    assert uploads == ["src/a.py"]
    store.add_files(oid, [("src/a.py", b"print(2)\n")])
    assert uploads == ["src/a.py", "src/a.py"] and store.read_files(oid) == {"src/a.py": "print(2)\n"}
