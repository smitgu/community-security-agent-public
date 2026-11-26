# Architecture

This page shows how the parts fit together and where to start reading. The [local trial](LOCAL_TRIAL.md) runs
on one computer with sample organizations and public information.

## The pieces

```text
 Browser  (http://localhost:5173, app/web)
    |  /api requests, proxied to the local API
    v
 Local API and tool server  (127.0.0.1:8787, app/server)  ----->  Public sources
    |            ^                                                (read-only requests)
    | the task   |  tool calls, over local MCP (/mcp/)
    v  (ACP)     |
 Agent harness  (a process Orrery starts; none with --backend none)
    |
    v
 The harness's model provider  (hosted, or a local model you configured)

 The triage code (app/core/risk_triage) runs inside the local API. It parses the files,
 serves the tools and checks the agent's answer.

 Local data folder (.data in the checkout, or ORRERY_DATA_DIR): trial files, feed cache,
 results, history, logs. The local API reads and writes it.
```

## Main components

- `app/web/`: the browser app (React, built with Vite).
- `app/server/orrery/`: the local API, the local tool server and the background jobs.
- `app/core/risk_triage/`: the triage code: file parsing, tools, answer checks, source readers.
- `app/agent/`: agent definitions, their skills (the instructions) and the mock replies.
- `app/data/`: shipped criteria and the registry of public sources (`sources.yaml`).
- `app/launcher/`: the scripts that `start.py` runs to set up and start everything.
- `vendor/agent_backend_switch/`: the connector to agent harnesses. It switches between the mock replies and
  an Agent Client Protocol (ACP) harness, and holds the harness profiles.
- `samples/`: the fictional organizations and incident scenarios the trial loads.
- `docs/` and `tests/`: guides, and the test suite.

## One analysis, step by step

1. In the browser, `app/web/src/ui/DivePanel.tsx` posts to `/api/orgs/{oid}/analyze`; the Vite dev server
   (`app/web/vite.config.ts`) proxies `/api` to the local API.
2. `app/server/orrery/routes/orgs.py` receives it and `queue_analysis` in `app/server/orrery/analysis.py`
   starts a background job, or queues one follow-up if a job is already running.
3. `_run_analysis` in the same file reads the organization's saved files through `app/server/orrery/store.py`
   and calls `agent_runner.run`.
4. `app/server/orrery/agent_runner.py` builds the inputs. `app/core/risk_triage/extract_org.py` parses the files
   without a model (packages, versions, addresses, hosts). `app/server/orrery/intel.py` supplies the cached public
   feeds and asks OSV.dev about the organization's packages.
5. `run_agent_triage` in `app/core/risk_triage/agent_triage.py` writes the task. `app/core/risk_triage/agent.py`
   sends it to the harness through `vendor/agent_backend_switch/agent_backend_switch/adapters/acp/adapter.py`.
   The harness calls Orrery's tools (`app/core/risk_triage/tools.py`) through `app/server/orrery/mcp_tools.py`.
6. Back in `agent_triage.py`, Orrery checks the answer. Quotes must be found in the files, and dependencies are
   checked against the parsed facts (`app/core/risk_triage/grounding.py`). A `confirmed` finding without findable
   evidence is shown as `assumed`. `agent.py` sends the problems back to the agent for up to two review rounds.
7. `analysis.py` stores the result and its history as JSON in the data folder, and streams progress events to the
   browser while it runs.

## What stays here, and what leaves

Orrery stores files, analysis results, history, cached feeds and sample shares on this computer. The browser,
API and tools communicate locally. The harness can send file excerpts and tool results to its model provider.

Reaches public sources: Orrery's own code requests the files of the sources that are on in
`app/data/sources.yaml`, and public blockchain data (`app/server/orrery/chain.py`). Your files are not part of
those requests, with two exceptions. OSV.dev receives the ecosystem, name and version of packages in your files.
FIRST EPSS receives the CVE ids of findings. This is the same with or without an agent.

Reaches the harness's provider: the harness receives the task, your file text that its tool calls read, and the
tool results, as written. The trial does not pseudonymize them. Orrery does not control where the harness
connects, and a harness may fetch web pages if its profile allows. With `--backend none` no model is called and
replies are marked as mock text. See [What leaves this computer](LOCAL_TRIAL.md#what-leaves-this-computer) for
the host list.

## Where to start reading

1. [`app/server/run.py`](../app/server/run.py): how the local API starts and why it listens only on this computer.
2. [`app/server/orrery/analysis.py`](../app/server/orrery/analysis.py): the analysis job, from start to stored result.
3. [`app/server/orrery/agent_runner.py`](../app/server/orrery/agent_runner.py): what the agent is given and which tools it may use.
4. [`app/core/risk_triage/agent_triage.py`](../app/core/risk_triage/agent_triage.py): the task, the answer shape and the checks.
5. [`app/agent/skills/orrery-triage/SKILL.md`](../app/agent/skills/orrery-triage/SKILL.md): the instructions the agent follows.

## Code and agent

Code collects the evidence, runs the tools, checks quotes and states, and derives deadlines.
The agent reads that evidence through the tools and judges applicability and priority.
Neither is trusted alone; [HOW-IT-DECIDES.md](HOW-IT-DECIDES.md) gives the rules step by step.

## Direction

[The product plan](plan.md) lists what works today and the ideas that are still open.
