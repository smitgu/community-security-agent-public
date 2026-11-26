"""Check a trial harness from the Python environment the launcher prepared."""

from pathlib import Path
import sys

import agent_backend_switch
from agent_backend_switch.adapters.acp.process import HarnessProcesses
from agent_backend_switch.adapters.acp.profiles import load
from agent_backend_switch.outcomes import NotCompleted


def version(harness: str, data_dir: Path) -> str | None:
    builtin = Path(agent_backend_switch.__file__).parent / "profiles"
    profile = load(harness, builtin_dir=builtin)
    processes = HarnessProcesses(profile, data_dir)
    try:
        return processes.submit(processes.version()).result(15)
    except (NotCompleted, OSError, TimeoutError):
        return None
    finally:
        processes.close()


if __name__ == "__main__":
    print(version(sys.argv[1], Path(sys.argv[2])) or "")
