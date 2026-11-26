# Demo samples

Test inputs for the risk-triage demo.

| Path | Role | Given to the agent under test? |
|---|---|---|
| `kairos-pay/` | Sample organization repository. This whole folder is what a user "uploads". | Yes |
| `kairos-pay.ground-truth.yaml` | Judgment criteria, fixed on 2026-10-03 before any agent run. | **Never** |
| `ashgrove-settlement/` | The verifier: a fictional operator of a hosted x402 facilitator that also maintains a fork-test harness for Across. Its profile makes it a provider for both, so needs, incidents and alerts about them reach it. | Yes (as its own organization) |
| `thornbury-bank/` | The bank: a fictional bank that holds USDC for corporate clients in MPC custody, keeps its own liquidity in a Safe and settles between Ethereum and Base through Circle CCTP. | Yes (as its own organization) |
| `quillon-systems/` | The system developer: a fictional developer of a withdrawal policy engine that institutions run in front of their custody signers; it answers needs about it with selective disclosure and VEX. | Yes (as its own organization) |
| `fenmark-labs/` | The protocol designer: a fictional team designing a cross-chain settlement protocol; nothing is deployed, so only its design documents are triaged. | Yes (as its own organization) |
| `larkspur-assurance/` | The auditor: a fictional audit practice with an audit engagement with Thornbury Trust Bank; its audit programme, the engagement's scope and the criteria it starts from (control ids only). | Yes (as its own organization) |
| `corriden-authority/` | The supervisor: a fictional supervisory authority to which Kairos Pay, Thornbury Trust Bank and Ashgrove Settlement report their incidents; its reporting rules, its register and its rule for trends. | Yes (as its own organization) |
| `wrenfield-lab/` | The researcher: a fictional research lab with a finding in the Quillon policy engine it discloses under an embargo, its disclosure policy, a drain detector and a labelled bench of synthetic episodes. | Yes (as its own organization) |
| `selvane-council/` | The standards body and sharing broker that operates the deployment: its sharing agreement, its rule for de-identified figures and its working notes for the next standards. Its member is the operator account. | Yes (as its own organization) |
| `samples.yaml` | The sample organizations, their profiles, their demo accounts and relationships, and the first screen and action for each role. Kairos Pay is the main example. The demo setup uses the sample ID as the organization alias. Loading a sample adds its files to the workspace and saves its profile when the workspace has none. | No |

## Rules

- The ground-truth file is kept outside the upload folder on purpose. Do not copy it into
  `kairos-pay/`, do not upload it, and do not include it in any prompt, context or tool output
  that an agent under test can see.
- Change the ground truth only before a run, never after seeing results. If the criteria must
  change, record the reason and treat earlier runs as graded under the old criteria.
- Paths in the ground truth (`must_cite`, `evidence`) are relative to `kairos-pay/`.

## What is real and what is fictional

Every sample organization is fictional, with its people, numbers, procedures and its own addresses; public software,
services, formats and advisory IDs keep their public names. None holds TLP:RED material: the demo's TLP:RED material
belongs to the head-to-head scenarios (each a community of its own) and is never shared outside the demo.

Everything about Kairos Pay is fictional: the company, teams, people, volumes, balances,
procedures, its own addresses (synthetic, e.g. `0x4b4149524f53...0001`) and the Solana payout
wallet. The following are real and public:

- counterparty contract addresses (USDC, USDT, WETH, Uniswap V3 SwapRouter, Chainlink ETH/USD,
  Across SpokePool on Ethereum, USDC on Base, Solana USDC mint and token programs);
- public package names and versions, and public advisory / malware IDs (GHSA, CVE, MAL) and
  MITRE AADAPT technique IDs referenced in the ground truth;
- public endpoints named in configuration (for example `https://x402.org/facilitator`).

No file contains real secrets; all credential values are `REPLACE_ME` placeholders.

## Known simplifications

- `gateway/package-lock.json` is trimmed to the root and the six direct dependencies, without
  integrity hashes.
- The compose file omits what a real Ethereum node needs to stay in sync (a consensus client
  and peer-to-peer egress); it only models how the RPC is exposed.
