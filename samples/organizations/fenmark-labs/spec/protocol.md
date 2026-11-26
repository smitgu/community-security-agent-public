# Fenmark Relay — protocol (draft 0.4, fictional sample)

## Flow

1. The sender calls `deposit(recipient, amount, destChain, deadline)` on the escrow; USDC
   moves into the escrow.
2. A relayer pays the recipient on the destination chain from its own balance and calls
   `recordFill(depositId)` there.
3. The destination contract sends a fill message to the source escrow through Chainlink CCIP.
4. On receipt, the escrow releases the deposit to the relayer named in the fill message.
5. If no fill message arrives before `deadline`, the sender may call `refund(depositId)`.

## Parameters

- `maxDeposit`: 500,000 USDC per deposit at launch.
- `deadline`: at least 2 hours after the deposit.
- Only messages from the registered destination contract and CCIP router are accepted.

## Commitments to integrators

- A deposit is either filled to the named recipient or refundable to the sender after its
  deadline; the escrow never releases to anyone else.
- Integrators are told of pauses and upgrades through the notice channel in
  `spec/threat-model.md`.
