"""The ordinary launcher recognizes released static UI without accepting an unrelated page on its port."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("orrery_web_test_start", ROOT / "app" / "launcher" / "start.py")
start = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = start  # dataclasses and main() resolve this launcher by its own name
_spec.loader.exec_module(start)

TITLE = "<title>Orrery — Community Security Agent</title>"
MARKER = '<meta name="orrery-app" content="web">'
ROOT_DIV = '<div id="root"></div>'
MODULE = '<script crossorigin type="module" src="/assets/index-release.js"></script>'
BUILT = TITLE + MARKER + ROOT_DIV + MODULE


def test_built_preview_and_the_existing_dev_server_are_expected_web_services():
    assert start.is_web(200, BUILT)
    assert start.classify(True, (200, BUILT), start.is_web) == "expected"
    assert start.is_web(200, TITLE + '<script type="module" src="/@vite/client"></script>')
    # The real source carries the marker that Vite preserves in the production entry page.
    source = (ROOT / "app/web/index.html").read_text(encoding="utf-8")
    assert start.is_web(200, source.replace('<script type="module" src="/src/main.tsx"></script>', MODULE))


@pytest.mark.parametrize("status,body", [
    (503, BUILT), (200, TITLE), (200, TITLE + ROOT_DIV + MODULE),
    (200, TITLE + MARKER + MODULE), (200, TITLE + MARKER + ROOT_DIV),
    (200, BUILT.replace('content="web"', 'content="other"')),
    (200, BUILT.replace("Orrery — Community Security Agent", "Another app")),
    (200, TITLE + "<!--" + MARKER + "-->" + ROOT_DIV + MODULE),
    (200, BUILT.replace('/assets/index-release.js', 'https://example.invalid/assets/index-release.js')),
])
def test_foreign_unhealthy_or_unbuilt_pages_are_not_expected_web_services(status, body):
    assert not start.is_web(status, body)
    assert start.classify(True, (status, body), start.is_web) == "other"


def test_the_web_launcher_keeps_its_identity_when_the_common_test_helper_is_loaded(monkeypatch):
    registered_name = start.__name__
    helper_name = "_orrery_common_start_identity_helper"
    absent = object()
    names = (helper_name, registered_name, "orrery_start_common", start._trial.__name__, start.local_report.__name__,
             start._platform.__name__, start._windows_processes.__name__, start._console.__name__)
    saved = {name: sys.modules.get(name, absent) for name in names}
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append("subprocess entry attempted")
        raise AssertionError("Loading the launcher test helper must not start a subprocess")

    try:
        with monkeypatch.context() as patch:
            for name in ("Popen", "run", "call", "check_call", "check_output"):
                patch.setattr(subprocess, name, blocked)
            assert sys.modules.get(registered_name) is start
            spec = importlib.util.spec_from_file_location(helper_name, ROOT / "tests" / "test_start_common.py")
            helper = importlib.util.module_from_spec(spec)
            sys.modules[helper_name] = helper
            spec.loader.exec_module(helper)
            assert helper.start is not start
            assert sys.modules.get(helper.start.__name__) is helper.start
            assert attempts == []
            assert start.main.__globals__ is start.__dict__
            assert sys.modules.get(registered_name) is start
            assert sys.modules.get(start.main.__globals__["__name__"]) is start
    finally:
        for name, previous in saved.items():
            if previous is absent:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
