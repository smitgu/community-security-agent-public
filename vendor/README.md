# vendor

Code that comes from elsewhere and is kept as received. You need it to run Orrery.

- `agent_backend_switch/`: the upstream package `agent_backend_switch`, with `BUNDLE.json` beside it recording its exact bytes.
- It installs with Orrery as a second source root (`pyproject.toml`) and keeps its import name.
- Do not edit it here; replace it from upstream.
