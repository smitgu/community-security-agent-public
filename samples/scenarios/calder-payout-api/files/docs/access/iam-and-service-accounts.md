# Access: payments roles, service accounts and API keys

Owner: IT Security. Last review: 2026-08-27 (quarterly access review Q3).

## 1. Identity sources

| Source | Used for | Notes |
|---|---|---|
| Calder SSO | People: Lumbrook console, bastion, SIEM, Keyhold | Hardware key required for admin roles |
| Kubernetes workload identity | Services reading secrets from Vaultmere | Binding per namespace and service account |
| Lumbrook local account | Break-glass only (`bg-admin@caldertrust.example`) | Not in SSO, so it works when SSO is down |
| Lumbrook API keys | Machine access to the Lumbrook API | Static bearer secrets, see section 4 |

## 2. Lumbrook console roles (SSO group → Lumbrook role)

| SSO group | Lumbrook role | Members |
|---|---|---|
| `lb-viewers` | Viewer | Finance, Compliance (read only) |
| `lb-makers` | Maker | Merchant Operations |
| `lb-approvers` | Approver | A. Ferreira, J. Holm, K. Mensah (Treasury Operations) |
| `lb-operators` | Operator | PayOps rota: R. Okafor, T. Brandt, L. Chua, P. Sato |
| `lb-admins` | Admin | E. Varga, S. Achterberg |

PayOps rota members stay in `lb-operators` permanently, not only in their on-call week.
What each role can do is in `vendor/lumbrook/admin-guide.md`, section 1.

## 3. Calder roles for payments systems

| Role | Grants | Members |
|---|---|---|
| `coin-operator` | `coinctl queue status/pause/resume`, `coinctl job list` | PayOps rota |
| `coin-approver` | `coinctl job cancel`, coin-payout limit changes | Treasury Approvers |
| `payments-secrets-admin` | Read and write `vaultmere://payments/*`; run `rotate-lumbrook-key` | SRE rota |
| `k8s-payments-admin` | kubectl in namespaces `payments` and `payments-coin` | SRE rota |

Roles are assumed on the bastion with `calder-login --role <role>` (SSO and hardware key).

## 4. Lumbrook API keys

| Key ID | Type | Service user | Used by | Scopes | IP allowlist | Secret kept in |
|---|---|---|---|---|---|---|
| `kid_calder_batch_02` | v2 | `svc-payout-batch` | payout-gateway (scheduler, beneficiary sync) | `batches:write`, `beneficiaries:write`, `releases:manage`, `payouts:read` | report mode since 2026-09-14 (NET-2291) | `vaultmere://payments/lumbrook/batch-key` |
| `kid_calder_coin_01` | v2 | `svc-coin-payout` | coin-payout (confirm paid) | `payouts:confirm`, `payouts:read` | enforce | `vaultmere://payments/lumbrook/coin-key` |
| `kid_calder_report_03` | v2 | `svc-siem-connector` | SIEM connector | `audit:read`, `payouts:read` | enforce | SIEM connector configuration |
| `kid_calder_recon_01` | v1 (legacy) | `svc-recon-tallyfen` | Tallyfen reconciliation connector | v1 key (no scopes) | not supported for v1 | Entered in Tallyfen's connector settings in 2024; Calder keeps no copy |

- The key is the credential. A workload identity only controls who can read the secret from
  Vaultmere; Lumbrook does not know about Calder identities.
- `kid_calder_batch_02` replaced `kid_calder_batch_01` in 2025-12. `kid_calder_batch_01` is
  revoked.
- Key actions (create, suspend, revoke, allowlist) are Lumbrook Admin actions in the console.

### Rotation

`rotate-lumbrook-key <name>` (on the bastion, role `payments-secrets-admin`) calls the
Lumbrook self-rotation endpoint with the key itself, writes the new secret to Vaultmere and
does a rolling restart of the service that uses it. It passes `grace_hours: 24` so that
running pods keep working until they restart. Names: `batch`, `coin`.

## 5. Break-glass Lumbrook Admin

- Account: `bg-admin@caldertrust.example`, a Lumbrook local Admin.
- Kept in Keyhold (Calder's privileged access manager), `https://keyhold.caldertrust.example`,
  safe `PAY-BREAKGLASS`, entry `lumbrook-bg-admin`.
- **Requesters:** groups `payops-oncall` and `secops-oncall`.
  **Approvers:** group `pam-breakglass-approvers` (SecOps rota and N. Osei). Nobody can
  approve their own request.
- The session opens in Keyhold's browser proxy, which fills in the password and the one-time
  code; the credential is never shown. The session is recorded. From request to open session
  usually takes 5 to 10 minutes.
- Keyhold changes the password when the session is checked in.
- Use when a Lumbrook Admin action is needed and no Admin answers within 5 minutes, or when
  SSO is down. Record the reason in the incident ticket.

## 6. Open items

| Ticket | Item | Status |
|---|---|---|
| IAM-1182 | Replace `kid_calder_recon_01` (v1) with a v2 key limited to `payouts:read` | Blocked: Tallyfen connector does not accept v2 keys yet |
| NET-2291 | Return `kid_calder_batch_02` allowlist to enforce | Waiting for prod-b NAT addresses |
| IAM-1207 | Remove leftover allowlist entries 192.0.2.40 and 192.0.2.41 | Open |
