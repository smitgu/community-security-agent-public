# Vellum Rates — Service description (client copy)

Vellum Rates Ltd (fictional). Composite FX and digital-asset rates, streaming API v3.
Document version 4.2, effective 2026-04-01. Extract filed by Marlow Treasury; Marlow's
own notes are marked **[Marlow]**.

## 1. Endpoints

| Endpoint | URL | Region |
|---|---|---|
| feed-a (primary) | `wss://feed-a.vellumrates.example/v3/stream` | Frankfurt |
| feed-b (secondary) | `wss://feed-b.vellumrates.example/v3/stream` | Dublin |
| History API | `https://api.vellumrates.example/v3/history` | |
| Status page | `https://status.vellumrates.example` | |

feed-b is an independent deployment: a separate region, separate venue connectivity and its
own composite engine. It is provided for resilience against regional, network or engine
failure on feed-a. Clients may switch between endpoints at any time without notice to
Vellum. Both endpoints authenticate with the same client API key.

## 2. Messages

Each update carries: `seq`, `ts` (UTC, ms), `pair`, `bid`, `ask`, `mid`, `twap5m` (5-minute
time-weighted average of this composite's mid), `method` (`WKD` or `WKE`, see §3),
`venues_used` (count). Status messages carry `pair` and `status` (`ACTIVE`, `SUSPENDED`).

## 3. Methodology

**Weekday (`WKD`), Sunday 21:00 UTC to Friday 21:00 UTC.** FX pairs are composed from
dealer streams and two FX ECNs, volume-weighted, with a 2% outlier filter.

**Weekend (`WKE`), Friday 21:00 UTC to Sunday 21:00 UTC.** FX markets are closed, so FX
pairs are derived from 24/7 venues trading fiat-referenced stablecoins against USDC
(for EUR/USD: EUR stablecoin / USDC books). The composite is the volume-weighted median of
the last 60 seconds across eligible venues: Brask Exchange, Orlan Digital, Kettering ATS and
Saltmarsh (an automated market maker on Ethereum). At least 3 venues must contribute. A venue
is excluded while its price is more than 8% from the cross-venue median. Weekend liquidity is
thinner than weekday liquidity; clients should apply their own risk controls to `WKE` prices.

## 4. Suspensions and corrections

- Vellum may suspend a pair at its own discretion (status `SUSPENDED`, no further mids until
  `ACTIVE`). A suspension applies to all clients. Clients cannot suspend or freeze pairs; the
  client portal is for tickets, usage and invoices.
- Vellum may restate composite values after an error. The History API returns 1-minute bars
  of the composite as currently published, so restated values replace the original ones.
- Vellum does not retain per-client delivery logs.

## 5. Support

| Priority | Scope | How | Response |
|---|---|---|---|
| P1 | incorrect data, outage | open a ticket in the client portal, then call the P1 line listed in the portal | 30 min, 24/7 |
| P2 | degraded service | portal ticket | 4 business hours |
| P3 | other | portal ticket | 2 business days |

## 6. Service levels

Availability 99.95% per endpoint per month. Service credits per schedule 2.

## 7. Erroneous data

7.1 Vellum's aggregate liability for erroneous data is limited to the fees paid by the client
in the 12 months before the claim.
7.2 A claim must be filed within 5 business days of the affected period and must include the
client's record of the messages as received for that period (`seq`, `ts`, `pair`, `mid` as
delivered). Claims without it are not assessed.

---

**[Marlow]** Contract MR-VR-2024-07, renewed 2026-04-01. Fees about USD 14,500 per month.
Portal accounts: three named Treasury staff. SRE has no portal account. The P1 phone line is
shown in the portal and was not copied here.
