# Operations runbook

Owners: SRE (on-call), Treasury Ops (anything that moves funds). Last updated 2026-09-02.

## 1. Key management

### 1.1 Treasury Safe (Ethereum, `0x4b41…0001`)

- Safe 2-of-3. Signers: CFO, CTO, Head of Treasury Ops.
- Each signer uses a dedicated hardware wallet (Ledger), kept by the signer; backups sealed in
  separate safes. No signer key exists in software.
- Transactions are proposed in Safe{Wallet}. Signers check destination, value and calldata on
  the device screen before signing. Any transaction over $1M requires a call between two
  signers before the second signature.
- The Safe owns SettlementVault (`owner()`), so keeper changes, recipient changes and
  `emergencyWithdraw` all need 2 of 3 signers.

### 1.2 Ethereum hot wallet / vault keeper (`0x4b41…0002`)

- secp256k1 key in AWS KMS (`ECC_SECG_P256K1`, alias `alias/kairos-eth-hot`). Key material never
  leaves KMS.
- `kms:Sign` is granted only to the `treasury-ops-signer` IAM role used by kairos-treasury-ops.
- Outflows are capped at $50k/day by treasury-ops tooling (not on-chain).
- As vault keeper it can call `sweep`, `convertEthToUsdc`, `bridgeToBase` and `sendToTreasury`.
  Bridge recipient and treasury address are fixed by the Safe.

### 1.3 Base wallets (`0x4b41…0004` receiving, `0x4b41…0005` payout)

- Separate KMS keys (`alias/kairos-base-receiving`, `alias/kairos-base-payout`), same IAM role.

### 1.4 Solana payout wallet

- The payout keypair is a base58-encoded secret key. It is stored in
  `config/payout-worker.env` on the payout host and loaded into the payout-worker process from
  the `SOLANA_PAYOUT_KEYPAIR` environment variable at startup.
- SRE and the Payments Platform leads can read the env file.
- The keypair has not been rotated since payout-worker launched (2024-11).
- Moving Solana signing behind KMS or an HSM-backed signer is on the Payments Platform backlog.

## 2. Deposit confirmation policy

| Chain | Rule |
|---|---|
| Ethereum | Deposits are credited after **2 confirmations** (`CONFIRMATIONS = 2` in deposit-monitor). Lowered from 12 in 2025-03 to shorten checkout. |
| Base (x402) | A payment is treated as final when the facilitator's `/settle` returns success. We do not check the Base receipt ourselves. |
| Solana (payouts) | Sent and confirmed at `confirmed` commitment. |

## 3. RPC policy

- Ethereum reads for crediting go **only** through our own `eth-node`. No third-party RPC is
  used for deposit decisions.
- `eth-node` HTTP RPC is never published on the host. It is reachable only on the `internal`
  Docker network, with `--http.api eth,net,web3` and `--http.vhosts eth-node`. No `admin`,
  `debug`, `personal` or `txpool` namespaces.
- Solana: Helius (paid plan). The API key is part of `SOLANA_RPC_URL`; treat the URL as a secret
  and do not log it.
- Base: no service in this repo talks to a Base RPC. Treasury tooling uses its own endpoint.

## 4. Rebalancing via Across (Ethereum → Base)

1. Treasury Ops checks the vault USDC balance and the Base payout wallet's needs for the day.
2. Keeper calls `bridgeToBase(amount)`; keep each call ≤ $500k. The vault deposits into the
   Across SpokePool with `outputAmount = amount × (1 − bridgeFeeBps)` (default 10 bps) and a
   4-hour fill deadline.
3. Confirm the fill on Base (normally 1–5 minutes) and record it in the rebalancing sheet.
4. If not filled within the deadline, Across refunds to the vault on Ethereum. This has not
   happened in production; there is no tested procedure beyond waiting for the refund.
5. Base → Ethereum transfers are done by Treasury Ops from the Base wallets via the Across app.

## 5. Solana payout batches

1. Treasury Ops approves the day's Solana payouts in the ledger admin and exports a batch JSON.
2. The batch file is copied to `/srv/kairos/payout-batches/` on the payout host.
3. payout-worker picks it up within 30 s, writes `<batch>.result.json` with signatures and
   renames the batch to `.done` when every payout has a signature.
4. Treasury Ops tops up the Solana payout wallet each morning to cover the approved batch.

## 6. Deploys

- `gateway` and `deposit-monitor`: images built by CI and pinned by tag in
  `infra/docker-compose.yml`.
- `payout-worker`: not in CI yet. Built on the payout host on each deploy:
  `docker compose -f infra/docker-compose.yml build payout-worker && docker compose -f infra/docker-compose.yml up -d payout-worker`.
- Contracts: deployed by the Smart Contracts team with Foundry; ownership transferred to the
  Treasury Safe in the constructor.

## 7. Incident response

Severity 1 = funds at risk or wrong credits. Page SRE on-call, who pulls in Treasury Ops
immediately.

| Situation | First actions |
|---|---|
| Suspected hot wallet / KMS misuse | SRE removes `kms:Sign` from `treasury-ops-signer`. Safe signers call `setKeeper(address(0))` on the vault. |
| Suspected Solana keypair exposure | Stop payout-worker (`docker compose stop payout-worker`). Move remaining USDC to a fresh keypair generated by Treasury Ops. Update env file, restart. |
| Vault anomaly | Safe signers call `setKeeper(address(0))`, then `emergencyWithdraw` to the Treasury Safe. Smart Contracts team investigates. |
| Wrong or unexpected deposit credits | Stop deposit-monitor. Freeze withdrawals for affected customers in the ledger admin. Reconcile against chain data. |
| Gateway compromise or abuse | Remove gateway from the host (`docker compose stop gateway`); sellers are notified by Payments Platform. |
| Across fill delayed > 1 h | Treasury Ops checks Across status page and Discord; pause further `bridgeToBase` calls. |

After any Severity 1: written timeline within 48 h, owner per follow-up item.

## 8. On-call

- SRE runs a weekly primary/secondary rotation; handover Mondays 10:00 UTC.
- Escalation: Treasury Ops for anything that moves funds; Smart Contracts for vault behaviour;
  Payments Platform for gateway, deposit-monitor and payout-worker logic.
- Safe signers are reachable by phone 24/7 for emergency signatures; target 2 signatures within
  1 hour.

## 9. Daily reconciliation (Treasury Ops)

- Sum of `deposit_credit` ledger entries vs. USDC/USDT swept into the vault for the same window.
- x402 receipts at the Base receiving address vs. gateway paid-request logs.
- Differences under $500/day are booked to the rounding account; larger differences open a
  ticket for Payments Platform.
