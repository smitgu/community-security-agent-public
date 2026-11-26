"""Start the Orrery demo server: python app/server/run.py [--host ADDRESS] [--port 8787]

Orrery listens on ORRERY_HOST or defaults to 127.0.0.1. Agents call the tools at ORRERY_MCP_URL.
When Orrery listens on a single address, it uses that address in the default tools URL.
Listening on every address (0.0.0.0 or ::) requires an explicit ORRERY_MCP_URL."""
import argparse
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("ORRERY_HOST") or "127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    log = logging.getLogger("orrery")
    if not os.environ.get("ORRERY_MCP_URL"):
        if a.host in ("0.0.0.0", "::"):
            log.error("Orrery listens on every address (%s). Set ORRERY_MCP_URL to the tools URL for your agent "
                      "(http://<host>:<port>/mcp/), then start Orrery again.",
                      a.host)
            sys.exit(1)
        address = f"[{a.host}]" if ":" in a.host else a.host
        os.environ["ORRERY_MCP_URL"] = f"http://{address}:{a.port}/mcp/"

    from agent_backend_switch.backend import BackendNotChosen, is_trial
    from agent_backend_switch.trial import listen_refusal
    from orrery.backend import require_choice, starting_with, trial_mcp_url
    from orrery.identity import data_dir

    data = data_dir()
    try:
        choice = require_choice(data)
        local = is_trial(choice)
        if local:
            if refusal := listen_refusal(a.host, variable="ORRERY_HOST"):
                raise ValueError(refusal)
            trial_mcp_url(os.environ["ORRERY_MCP_URL"])
    except BackendNotChosen as e:
        log.error("%s", e)
        sys.exit(1)
    except ValueError as e:
        log.error("Orrery does not start: %s", e)
        sys.exit(1)

    from orrery.data_steps import StepError
    from orrery.steps import bring_up_to_date

    try:  # before it serves, and it serves the data until it ends: no other Orrery applies steps to it meanwhile
        bring_up_to_date(data, lambda line: log.info("Orrery's data: %s", line),
                         lambda line: log.warning("Orrery's data: %s", line), serve=True)
    except StepError as e:
        log.error("Orrery does not start: %s", e)
        sys.exit(1)
    with starting_with(data, choice):
        options = {"proxy_headers": False} if local else {}
        uvicorn.run("orrery.app:app", host=a.host, port=a.port, log_level="info", **options)
