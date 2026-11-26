"""identity/: the agent backend Orrery runs with is chosen once and kept in identity/backend.json (the bundled
``agent_backend_switch.backend``); a platform installation's data folder never opens as a trial, and a trial's never
as the platform. A data folder an earlier Orrery wrote was a platform installation: it is given that choice,
{"backend": "platform", "harness": null, "ports": {}}, as the backend API writes it. A choice already there is left as
it is. A new data folder holds nothing yet, so this step is recorded for it, not run: its setup chooses.
"""
import json
import os
import uuid


def upgrade(root):
    folder = root / "identity"
    path = folder / "backend.json"
    if not folder.is_dir() or os.path.lexists(path):
        return
    temporary = folder / f".backend-{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps({"backend": "platform", "harness": None, "ports": {}}, sort_keys=True),
                             encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
