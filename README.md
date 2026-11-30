# Community Security Agent

Community Security Agent is a local-first web application that shows an organization which security
advisories and incidents matter to it, why they matter, and by when to act. Its interface is called Orrery.

The project is developed and maintained by researchers and contributors
working with the [Cyber SMART Research Center](https://cybersmartcenter.org/),
a U.S. National Science Foundation Industry-University Cooperative Research
Center (IUCRC).
This work is done in collaboration with the
[Blockchain Governance Initiative Network (BGIN)](https://bgin-global.org/).

![The globe after an analysis of the sample organization Kairos Pay: value moving on Ethereum, Kairos Pay and its components, threats and community members](docs/images/orrery-scene.png)

The application can:

- read an organization's own files and keep an inventory of what it runs and depends on;
- read public sources and match new advisories, incidents and indicators to that inventory;
- have your own AI agent sort the matches into priorities, chokepoints and ruled-out items, each with its
  evidence and the file and line it rests on;
- compute act-by dates in code, and record who reviewed or overruled a finding and why;
- plan an incident response from the controls the organization can carry out; and
- draft what to share with other organizations, check a draft before it is shared, and show what others shared.

<p align="center">
  <img src="docs/images/orrery-paths.png" width="600" alt="How a compromised @solana/web3.js release would reach Kairos Pay through its payout worker, and where the recommended countermeasure acts">
</p>

## Where it is going

The goal of Community Security Agent is to close the most dangerous gaps within minutes, before attackers
reach them, together with everyone in the community who can check them. The long-standing practice,
coordinated disclosure, holds details back for weeks or months until a patch is ready. On a public blockchain
that is too late: funds can be gone minutes after a weakness becomes usable.

## Project status

This release is a local trial for evaluation. It runs on your computer with the supplied sample
organizations and public information. It has not been hardened for production or multi-user deployment.

**Use the sample organizations and public information only. Keep your organization's own files and
confidential or personal information out of the trial.** An agent you connect can send what you enter to
its model provider. [What leaves this computer](docs/LOCAL_TRIAL.md#what-leaves-this-computer) lists the
hosts involved.

## Get started

You need:

- Python 3.13 or newer
- Node.js 22.12 or newer in the 22 series, Node.js 24, or Node.js 26 or newer, with npm
- Git

1. Clone this repository and open a terminal in its folder.

2. Start the application. The first start installs its Python and web dependencies.

   ```sh
   python start.py --backend none
   ```

   Open the one-use link the terminal prints and choose a sample organization. Without an agent, Orrery
   still reads the public sources and shows them on the map and in the Sources list. Replies are fixed
   text, marked as mock.

3. Connect an agent for real analyses. OpenCode 1.x is the tested harness. Install it, sign in to a model
   provider as the [OpenCode setup](docs/LOCAL_TRIAL.md#analyze-with-opencode) describes, then start with:

   ```sh
   python start.py --backend acp --harness opencode
   ```

   Your data is kept when you switch.

Use `python3` if that is how you start Python 3.13 or newer. The [local trial guide](docs/LOCAL_TRIAL.md)
covers local models, other harnesses, where the data is kept, and how to stop the trial and remove its data.

## How it works

```text
your files ─────┐
                ├─> Orrery's code ─> evidence ─> your agent ─> Orrery's code ─> Use and Share screens
public sources ─┘   inventory,                   triage        checks the
                    matching, dates                            answer
```

- Orrery's own code builds the inventory, matches public records to it, computes the act-by dates, and
  checks the lines and records the agent cites.
- The agent you connect evaluates the evidence. It runs in a harness that speaks the Agent Client Protocol
  (ACP), such as OpenCode, with the model you choose.
- [How Orrery decides](docs/HOW-IT-DECIDES.md) describes each step and says which parts are code and which
  are the agent's.

## Repository layout

| Folder | What it holds |
| --- | --- |
| `app/` | The application: `core` (matching, act-by dates, the triage model), `server` (the local API), `web` (the interface), `agent` (the agent's definitions and skills, and the fixed replies used without an agent), `data` (the sources and criteria it ships), `launcher` (what `start.py` runs). |
| `samples/` | Sample organizations and incident scenarios. |
| `tests/` | Tests for the core and the server. The interface's tests are in `app/web/test`. |
| `vendor/` | The connector to agent harnesses, bundled from its own project. You can follow the application without reading it. |
| `docs/` | Guides and design documents. |

About half of the files are the application under `app/`. The rest are tests, sample organizations and
scenarios, and the bundled connector.
[Architecture](docs/ARCHITECTURE.md) shows how the parts fit and where to start reading.

## Documentation

- [Local trial guide](docs/LOCAL_TRIAL.md): setup, agents and models, data, and what leaves the computer
- [Using Orrery](docs/USING.md): the screens, task by task
- [How Orrery decides](docs/HOW-IT-DECIDES.md): the rules, the evidence and the agent's part
- [Architecture](docs/ARCHITECTURE.md): the components and where to start reading
- [Product plan](docs/plan.md): what works today and ideas to shape
- [Standards Input Report](docs/standards-input-report/README.md): a draft standard, not specific to this
  application, for reporting how standards are used and where they stop; Orrery writes these reports
- [Changelog](CHANGELOG.md)

## Coming from the August 2026 prototype

The prototype's source is kept at the tag `prototype-2026-08`. This release uses local files in place of
the prototype's PostgreSQL, ChromaDB and Discourse services, and starts with a fresh data folder. To keep
old data, export it before you remove the old checkout, as the
[local trial guide](docs/LOCAL_TRIAL.md#coming-from-the-august-2026-prototype) describes.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for project scope, review expectations,
and the pull request process. [`SECURITY.md`](SECURITY.md) says how to report a security issue.

## License

Copyright (c) 2026 Community Security Agent Contributors.

This project is licensed under the [MIT License](LICENSE). Third-party
dependencies installed through the Python and npm package manifests remain
subject to their respective licenses and are not relicensed by this project.
[`NOTICE`](NOTICE) lists them.
