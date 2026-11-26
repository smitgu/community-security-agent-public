# Egress addresses and allowlists

Owner: Cloud Networking. Last updated 2026-09-15.

## Calder egress addresses

| Source | Address | Status |
|---|---|---|
| prod-a NAT gateway 1 | 198.51.100.17 | Active since 2026-09-14 |
| prod-a NAT gateway 2 | 198.51.100.18 | Active since 2026-09-14 |
| prod-b NAT gateways | to be confirmed (NET-2291) | Standby cluster; used only after a failover |
| Office and VPN | 198.51.100.40 | People: console, bastion |
| Old data-centre egress | 192.0.2.40, 192.0.2.41 | Decommissioned 2026-09-14 (change CHG-7710) |

Calder traffic leaves from no other address. Any other source address on a Calder credential
is not Calder's.

## Lumbrook API allowlists

Configured per API key in Lumbrook (Admin only). Modes are described in
`vendor/lumbrook/admin-guide.md`, section 4.

| Key | Entries | Mode |
|---|---|---|
| `kid_calder_batch_02` | 192.0.2.40, 192.0.2.41, 198.51.100.17, 198.51.100.18 | **report** since 2026-09-14 10:00 |
| `kid_calder_coin_01` | 198.51.100.17, 198.51.100.18 | enforce |
| `kid_calder_report_03` | 203.0.113.190, 203.0.113.191 (SIEM vendor egress) | enforce |
| `kid_calder_recon_01` | none (v1 key, allowlists not supported) | n/a |

**NET-2291.** During the NAT migration the batch key was set to report mode so that a failover
to prod-b would not stop payouts. It goes back to enforce once the prod-b NAT addresses are
confirmed and added. Compensating control until then: SIEM rule PAY-API-003.

## Inbound

- `hooks.caldertrust.example` (coin-webhook) accepts connections only from Lumbrook's webhook
  sources 192.0.2.150 and 192.0.2.151; coin-webhook also checks the signature.

## Notes

- `api.lumbrook.example` and `console.lumbrook.example` are public SaaS endpoints. Calder's
  firewall and egress proxy see only Calder's own traffic to them. Where else a key can be
  used from is decided by the allowlist in Lumbrook.
