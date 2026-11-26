# Fenmark Labs — settlement protocol design (sample)

> Fictional sample. Fenmark Labs, the Fenmark Relay protocol, its parameters and people are
> invented for the Orrery demo. Public names (USDC, Ethereum, Base, Chainlink CCIP, Across,
> OpenZeppelin) refer to public software; nothing here is a statement about those projects.

Fenmark designs **Fenmark Relay**, a protocol for settling stablecoin transfers between
Ethereum and Base: a sender locks USDC in an escrow on the source chain, a relayer pays the
recipient on the destination chain from its own funds, and the escrow releases to the relayer
once the fill is proven. Nothing is deployed yet; this repository is the design.

## What we protect

- The escrow contract's funds and its release rule (`contracts/FenmarkEscrow.sol`,
  `spec/protocol.md`).
- The fill proof that releases escrowed funds, carried by Chainlink CCIP (`spec/protocol.md`).
- The admin powers: pause, parameter changes and upgrades (`spec/threat-model.md`).

## What we want to know before deployment

- Which attack techniques and incident classes apply to this design, and which of our
  assumptions they break (`spec/threat-model.md`, open questions).
- What we must commit to the institutions that will integrate it (`spec/protocol.md`).
