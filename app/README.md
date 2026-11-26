# app

Orrery's own application. You need it to run Orrery.

- `launcher/`: `start.py` and `scripts/`, which set up and start everything (the root `start.py` runs it).
- `core/risk_triage/`: the triage code, installed as the `risk_triage` package.
- `server/`: the API server (`server/run.py`).
- `web/`: the web app; its build goes to `web/dist` (not tracked).
- `data/`: the criteria and demo data the server ships.
- `agent/`: agent definitions, their mock replies and skills.
