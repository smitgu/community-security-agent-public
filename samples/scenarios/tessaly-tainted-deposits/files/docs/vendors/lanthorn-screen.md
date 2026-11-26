# Vendor summary: Lanthorn Screen

Lanthorn Analytics Ltd. (fictional). Prepared by Compliance and Procurement for the renewal of
2026-02-18. Contract: Standard tier, 12 months from 2026-03-01. Owner: Compliance.

## What Tessaly buys

- **Risk list feed.** A snapshot of every address Lanthorn has labelled, with a category
  (sanctions, stolen_funds, scam, mixer, ransomware, darknet, gambling, exchange, …) and a risk
  level (none, low, medium, high, severe). Lanthorn regenerates the snapshot every 15 minutes.
  The Standard tier includes 4 full pulls a day; extra pulls are billed per pull.
- **Real-time API** (`/v2/address-risk`). Returns the current label of one address. It uses the
  same label database as the feed and does no tracing of its own. The Standard tier includes
  20,000 calls a month; to stay within it, crediting calls the API only for deposits of
  USD 1,000,000 or more.
- **Portal.** Case search, address reports, alerts on watched addresses. Compliance holds 4 seats.

## Coverage and timing (Lanthorn service description, section 4)

- Chains: Ethereum (full coverage); Lyrae (beta since 2026-06; labels may lag Ethereum by hours).
- New incidents: addresses named by the victim in a public report are typically labelled
  stolen_funds 2–6 hours after the report. Addresses further downstream (second hop and beyond,
  bridged funds) are labelled after analyst tracing, typically 12–48 hours.
- Address reports from clients join the same analyst queue. No turnaround is committed.
- Labels describe addresses only. Lanthorn does not score Tessaly's customers.

## Tessaly integration

- screening-sync pulls the feed on `lanthorn.refresh_cron` in `config/crediting.yaml` and
  replaces the crediting cache. Between pulls the cache does not change.
- `screenctl cache refresh` triggers an extra pull (billed). A pull brings only the labels
  Lanthorn has published by then.
- Deposits are held when the sender's risk is high or above.
- API key: `vault://payments/lanthorn/api-key` (Payments Engineering).

## Support

- Support portal; for urgent matters the portal's urgent flag (Standard tier: response target
  1 hour, 24/7).

## Review findings (2026-02)

- Real-time threshold of USD 1,000,000 accepted as a cost trade-off. Compensating control: the
  large-deposit notifier on Ethereum (notification only).
- Lyrae beta coverage accepted for the Lyrae launch (planned 2026-07). Open: large-deposit
  notifier for Lyrae (CRED-230).
