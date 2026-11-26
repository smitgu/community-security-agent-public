# Tessaly Exchange (fictional)

Tessaly Exchange is a mid-size crypto exchange. Customers deposit ETH on Ethereum and on the
Lyrae network to per-account deposit addresses, trade, and withdraw crypto (Ethereum, Lyrae)
or US dollars to their bank (through Calderbank Trust).

- `services/crediting/`: deposit crediting (confirmations, screening, credit).
- `services/withdrawals/`: crypto withdrawal processor (Ethereum and Lyrae).
- `services/payouts/`: fiat payout file builder (legacy payouts service).
- `config/`: crediting and withdrawal configuration, production values.
- `docs/architecture.md`: components and data flows.
- `docs/asset-inventory.md`: wallets, bank accounts, systems, where credentials are kept.
- `docs/ledger-console-guide.md`: roles and admin actions in the ledger console and CLIs.
- `docs/runbooks/incident-response.md`: Operations incident runbook.
- `docs/compliance/holds-freezes-returns.md`: compliance policy on holds, freezes, returns, reporting.
- `docs/oncall-and-approvals.md`: rotations, response times, who approves what.
- `docs/withdrawal-processing-schedule.md`: when crypto withdrawals and fiat payouts go out.
- `docs/vendors/lanthorn-screen.md`: the address screening vendor.

All addresses and bank identifiers in these files are synthetic. All times are UTC.
