# Pellridge Custody (fictional)

Pellridge Custody is a qualified custodian for funds and corporate treasuries. Client
assets sit in segregated MPC wallets on Ethereum. Clients can move USDC to the Corvane L2
settlement venue, which Pellridge reaches through the Corvane bridge.

- `services/bridge-relay/`: the service that moves approved client transfers through the
  Corvane bridge.
- `config/`: transfer limits and environment.
- `docs/treasury-policy.md`: limits approved by the Treasury Committee.
- `docs/vendor-review-corvane.md`: due-diligence notes on Corvane.
- `docs/risk-register.md`: open risks.
