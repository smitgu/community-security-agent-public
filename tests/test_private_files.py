"""A private directory protects the files stored in it."""
from __future__ import annotations

import os
import stat

from orrery import private_files


def test_private_directory_keeps_an_owner_only_file(tmp_path):
    path = tmp_path / "nested" / "private"
    assert private_files.private_dir(path) == path
    sample = path / "sample.txt"
    sample.write_text("Saved test document.", encoding="utf-8")
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
        sample.chmod(0o600)
    assert private_files.exposed(sample) is None
    assert sample.read_text(encoding="utf-8") == "Saved test document."
