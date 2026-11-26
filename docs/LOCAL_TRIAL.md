# Trying Community Security Agent (Orrery) on your own computer

**The local trial is not protected.** Use the supplied sample organizations and public information only.
Do not enter confidential or personal data, even with a local model. Orrery listens only on this computer.
It reads public sources, and a harness can still send your inputs to its provider
([what leaves this computer](#what-leaves-this-computer)).

## Before you start

Have **Python 3.13+** and **Node.js 22.12+** with npm on your PATH. Use **Git** to get the checkout.
The launcher accepts Node 22.12 and later in the 22 series, Node 24, and Node 26 or later.
The trial needs no Docker. The first start downloads Orrery's Python and web dependencies.

Run the commands below from the checkout root. Use `python3` if that is how you start Python 3.13 or later.
If you already use Orrery, [choose a separate data directory](#find-and-delete-trial-data) first.

## Analyze with OpenCode

Install OpenCode 1.x:

```sh
npm install -g opencode-ai@1
```

The trial rejects OpenCode 2.x. Use any provider OpenCode supports. Sign in with `opencode auth login`
or configure the provider in `opencode.json`. [OpenCode 1.x provider setup](https://github.com/anomalyco/opencode/blob/v1.19.6/packages/web/src/content/docs/providers.mdx).

A capable hosted model can return an analysis in a few minutes. If the data can only go to a local model,
follow [Try OpenCode 1.x with Ollama](#try-opencode-1x-with-ollama). Start the trial with its OpenCode profile.

```sh
python start.py --backend acp --harness opencode
```

Use one browser on this computer and do not share the one-use link the terminal prints. If the launcher
does not open it for you, open the printed link, then choose a sample organization.
To use another browser than your default, add `--no-browser` and open the printed link there.

## Without an agent

You can open the app without an agent. Orrery's own code still reads the public sources, and the map
and the Sources list show them. Findings need an agent. Without one, replies are marked as mock text.
No provider account is needed.

```sh
python start.py --backend none
```

## Compare trial modes

OpenCode and Gemini CLI are named profiles for the Agent Client Protocol (ACP). Custom ACP uses a profile file you supply.

| Capability | Mock (`none`) | OpenCode (`opencode`) | Gemini CLI (`gemini-cli`) | Custom ACP |
| --- | --- | --- | --- | --- |
| Agent | No agent. Replies are marked as mock text. The public sources are read and shown. Findings need an agent. | OpenCode runs locally and generates replies | Gemini CLI runs locally and generates replies | Your ACP adapter runs locally and generates replies |
| Sign-in | No Orrery account. The one-use link opens a local session. | Same local session. Configure any provider access in OpenCode. | Same local session. Set up an eligible Google option in Gemini CLI. | Same local session. Authenticate with your harness or provider separately. |
| Storage | Local files. No encryption or backup by Orrery. | Same local files. OpenCode keeps separate conversation copies. | Same local files. Gemini CLI can keep separate copies. | Same local files. Your harness can keep separate copies. |
| Search | No search over shared records or the provenance graph | Same limit. Web fetching only for agents with that tool. | Same limit. The profile maps web search and fetching for agents with those tools. | Same limit. Web access depends on your profile and harness. |
| Sharing | Sample shares publish only inside the trial | Same local sharing | Same local sharing | Same local sharing |
| Model | None | Set in OpenCode. The Ollama recipe below uses a local model. | The Google model set in Gemini CLI | Set in your harness. Can be local or hosted. |

For a share preview, the trial checks the terms you list, Orrery's patterns, and common secret formats.
It does not look for names, places, or other personal data in general. These checks do not mask model inputs.

## What is missing

The banner at the top of the app says **Local trial — not protected. Use sample data only.** It lists the
missing protections below. Choose **What is missing** to open **This installation** and see what is active.
The model picker shows the same capability details.

| Missing protection | What it means in the trial |
| --- | --- |
| Pseudonymization of model calls | An ACP harness receives your text and task data as written. The mock does not call a model. |
| Egress control | Orrery listens only on this computer. It does not control which network destinations the harness contacts. |
| Organization policy | The same local user can switch between sample organizations. There are no separate organization identities or centrally enforced rules for data, tools, or models. |
| Platform approvals | No platform asks you to approve a tool call. Orrery answers the harness's permission requests automatically. |
| Audit records | Launcher logs and harness histories are not a platform audit trail of actions and decisions. |
| Sign-in | The link binds a browser to a local session. It does not verify who is using that browser or protect against someone with access to your local account. |
| Provenance and verification | A platform's provenance search and automatic verification are not here. An ordinary agent can be wrong; Orrery checks what its own code can check, the cited lines and records. |

## What leaves this computer

Orrery listens only on this computer and reads public sources. Without an agent (`--backend none`) it reads
the same sources and sends the same requests as with one. It contacts the hosts listed below.

| Destination | What is sent |
| --- | --- |
| `api.llama.fi` (DeFiLlama), `www.cisa.gov` (CISA KEV), `raw.githubusercontent.com` (OFAC addresses list, MITRE AADAPT), `www.ic3.gov` (FBI notice) | Ordinary requests for the public files. Your files are not part of them. |
| `storage.googleapis.com` (OSV change lists) | The download path names the package ecosystem, such as npm or PyPI. |
| `api.osv.dev` (OSV.dev) | The ecosystem, name and known version of packages in your files, to ask for advisories. |
| `api.first.org` (FIRST EPSS) | The CVE ids of findings. |
| `ethereum-rpc.publicnode.com`, `eth.drpc.org` (Ethereum RPCs built into `chain.py`) | Standard requests for public blockchain data. Your files are not part of them. |

The hosts are those in `app/data/sources.yaml` that are on by default, plus the built-in RPCs. Sources marked
optional there stay off unless you turn them on. A harness is separate: it sends its own messages and tool
results as its model provider requires, and Orrery does not control where it connects.

## Before using an ACP harness

Orrery ships profile definitions, not harnesses or models. It does not broker accounts, sign-in, provider
keys, or billing. Install and configure the harness and model separately. Keep credentials in the harness's
own setup, not in an Orrery prompt or profile.

The launcher prepares the Python ACP transport ([Python ACP SDK](https://pypi.org/project/agent-client-protocol/1.0.0/))
along with Orrery's other Python packages. You do not install it yourself.

## Try OpenCode 1.x with Ollama

The `opencode` profile disables shell commands and direct file writes. It enables web fetching only when
the named Orrery agent has a matching web tool. It allows only the Orrery Model Context Protocol (MCP)
tools for that run, not tools from your other MCP servers. Inputs may reach the model provider as written.
OpenCode keeps its own copies of conversations.

1. [Install OpenCode 1.x](#analyze-with-opencode) and install Ollama. Make sure `opencode` and `ollama`
   are on your PATH. If Ollama is not running, open its app or run `ollama serve` in a separate terminal.

   [OpenCode V1 guide](https://opencode.ai/v1/docs/) · [Ollama downloads](https://ollama.com/download)
2. Pull the pinned model. The download is **6.6 GB**.

   ```sh
   ollama pull qwen3.5:9b-q4_K_M
   ```

   [Ollama tag list](https://ollama.com/library/qwen3.5/tags)

3. Merge this into your user-level OpenCode 1.x settings file: `~/.config/opencode/opencode.json` on macOS and
   Linux, or `%USERPROFILE%\.config\opencode\opencode.json` on Windows. The trial starts the harness in its own
   working directory, so do not rely on a config in the checkout. The selector uses the exact tag from the pull command.

   ```json
   {
     "provider": {
       "ollama": {
         "npm": "@ai-sdk/openai-compatible",
         "name": "Ollama",
         "options": { "baseURL": "http://127.0.0.1:11434/v1" },
         "models": {
           "qwen3.5:9b-q4_K_M": { "name": "Qwen 3.5 9B (Q4_K_M)" }
         }
       }
     },
     "model": "ollama/qwen3.5:9b-q4_K_M"
   }
   ```

   [OpenCode V1 migration guide](https://opencode.ai/docs/migrate-v1/)

4. Set Ollama's context length to 32k or more, and higher if your computer has the memory. Use Ollama's
   settings, or set `OLLAMA_CONTEXT_LENGTH=32768` before `ollama serve`. Restart the Ollama server if you
   change its environment. At 4k, Orrery's requests and the model's answers can be cut.
   [Ollama context settings](https://docs.ollama.com/context-length)

5. Stop any running trial, then start OpenCode mode and use the new browser link.

   ```sh
   python start.py --backend acp --harness opencode
   ```

   On a laptop GPU one analysis can take twenty minutes or more.

The OpenCode profile targets 1.x for release tests. It rejects 2.x, which has not been verified for this trial.

## Try Gemini CLI

A personal Google sign-in cannot be used here.

- Use Gemini CLI `>=0.65,<1`. Configure a paid Gemini API key from a project with active billing, Vertex AI,
  or Gemini Code Assist Standard or Enterprise outside Orrery. The `gemini-cli` profile is not tested at releases.
  [Gemini CLI authentication](https://geminicli.com/docs/get-started/authentication/)
- The Gemini API free tier is not the paid API option above. Under Google's Unpaid Services terms, Google uses
  prompts and responses to provide, improve, and develop its products and may have human reviewers process them.
  For users in the European Economic Area, Switzerland, or the United Kingdom, the Paid Services data-use terms
  apply even to unpaid quota. [Gemini API terms](https://aistudio.google.com/docs/terms#data-use-unpaid)

Stop any running trial, then run the command below and use the new link.

```sh
python start.py --backend acp --harness gemini-cli
```

## Bring a custom ACP harness

Install a harness or adapter that speaks ACP over standard input and output. Configure its model and sign-in
outside Orrery. Use only an executable and profile you trust. The harness runs under your account, inherits
your environment, and is not sandboxed by the trial.

Save a JSON profile and pass its path when starting the trial.

```sh
python start.py --backend acp --harness path/to/profile.json
```

The [profile parser](../vendor/agent_backend_switch/agent_backend_switch/adapters/acp/profiles.py) requires exactly these top-level
fields. See the [OpenCode profile](../vendor/agent_backend_switch/agent_backend_switch/profiles/opencode.json) and the
[Gemini CLI profile](../vendor/agent_backend_switch/agent_backend_switch/profiles/gemini-cli.json) for the two launch formats.

| Field | Value |
| --- | --- |
| `profile` | The integer `1` for this profile format |
| `name` | A nonempty identifier safe to use as a directory name |
| `label` | The nonempty harness name shown to the user |
| `command` | The executable name on PATH or its absolute path |
| `args` | A JSON array of string arguments for the ACP process |
| `version` | An object with `command`, a nonempty array of strings for the version probe, and `range`, a version specifier such as `>=1,<2` for supported harness versions |
| `env` | An object mapping environment names to fixed string overrides. Do not put keys in the profile. |
| `launch_config` | An object with `kind` (`env-json` or `settings-file`), `variable` (the environment variable name), `template` (a JSON object), and optional `web_allow` (harness web tool names) |
| `tools` | A map from platform tool names or glob patterns to harness tool names or `null` for unavailable tools |
| `mcp_prefix` | The harness's nonempty MCP tool name prefix, such as `{app}_` for `orrery_` |
| `takes_limits` | A string array declaring which limits the harness takes. Use `[]` if the harness sets its own temperature and output limit. This field does not enforce limits. |
| `sign_in_help` | A nonempty message shown when the harness needs authentication |
| `removes` | A string array describing what the profile disables. This field does not disable tools on its own. |
| `tested_at_releases` | A boolean describing release test coverage. Use `false` for your own profile. |

With `env-json`, the launch variable contains the JSON. With `settings-file`, it contains the path to the
generated settings file. `{app}` expands to `orrery` in the template and MCP prefix.

Orrery has not verified the options below end to end. Startup and sign-in, ACP sessions and tool restrictions,
model routing including local inference, and harness shutdown and data cleanup are unverified. Loading a
profile does not verify any of this.

- **Claude Code** runs through `claude-agent-acp`. Use the bundled Claude CLI and leave `CLAUDE_CODE_EXECUTABLE`
  unset. Sign in to that CLI with your own Anthropic account directly through Anthropic. This is a hosted Claude
  route, not a local model recipe. [Claude ACP adapter](https://github.com/agentclientprotocol/claude-agent-acp#standalone-executables) · [Anthropic sign-in](https://code.claude.com/docs/en/authentication)
- **Codex** runs through `codex-acp`. Set up your own Codex access outside Orrery. Codex CLI documents local
  Ollama and LM Studio providers, but neither has been verified through the adapter in Orrery.
  [Codex ACP adapter](https://github.com/agentclientprotocol/codex-acp) · [Codex model providers](https://learn.chatgpt.com/docs/config-file/config-advanced#custom-model-providers)
- **Goose** has its own ACP server. Its model settings include local Ollama and LM Studio.
  [Goose ACP](https://goose-docs.ai/blog/2026/04/08/goose-acp-and-new-tui/) · [Goose model providers](https://goose-docs.ai/docs/getting-started/providers/)
- **GitHub Copilot CLI** is proprietary and requires an active Copilot subscription for GitHub-hosted use.
  Its ACP mode is in public preview. GitHub also documents local models through Ollama, which have not been
  verified in this trial. [Copilot CLI requirements](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli) · [Copilot ACP mode](https://docs.github.com/en/copilot/reference/copilot-cli-reference/acp-server) · [Copilot model options](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-llm-models)

## Switch trial modes

[Stop the trial](#stop-the-trial), keep the same data directory, and start with the command for the mode
you want. Use `--backend none` to return to fixed replies. For an ACP mode, use `--backend acp --harness`
with the profile name or JSON path. Orrery saves the choice for the next start and issues a new browser link.
A trial and a shared installation use separate data directories.

## Find and delete trial data

The launcher prints the resolved data directory. `ORRERY_DATA_DIR` wins when it is set. Otherwise a checkout
that already has a `demo/.data` folder keeps using it, and a fresh checkout uses `.data` at the checkout root.
Use the same `ORRERY_DATA_DIR` in every terminal that starts, switches, or stops this trial. Use a separate
directory if the default one already holds a shared Orrery installation.

The directory holds trial files under `trial/`, the saved mode in `identity/backend.json`, and launcher
messages in `logs/start.log`. To discard the trial, stop it and delete its data directory after checking
the path. Deleting it does not delete conversation copies kept by the harness or data already sent to a
provider. Check the harness's and provider's own history and retention controls separately.

## Coming from the August 2026 prototype

The prototype was a separate application. Keep a copy of its checkout and export its data before you remove
anything: use `pg_dump` for its PostgreSQL database, and copy `chroma_db/` and `backend/discourse_mock_db.json`
if you used them. The prototype's tagged source and those exports let you reopen the old data. After you have
checked the database restore, you can remove the old `postgres_data` Docker volume if you no longer need it.

Start this trial with a fresh data directory. It uses local files and sample organizations in place of the
prototype's PostgreSQL, ChromaDB, and Discourse services. An ACP harness supplies real analyses; with
`--backend none` the fixed replies are labelled as mock text.

## Stop the trial

Press **Ctrl+C** in the launch terminal. From another terminal at the checkout root, use the same
`ORRERY_DATA_DIR` and run the command below without `--backend` or `--harness`.

```sh
python start.py --stop
```

Orrery does not stop services you started separately, such as Ollama.
