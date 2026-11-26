# Vendors and public services (fictional sample)

| What | Who | Used for |
|---|---|---|
| MPC custody | a custody provider (contract on file) | client deposit and reserve wallets, withdrawal policy |
| Cloud HSM | our cloud provider's key management service | treasury Safe signer keys |
| RPC | Infura and Alchemy | reads on Ethereum and Base, two must agree |
| USDC | Circle | client balances; CCTP for Ethereum and Base settlement |
| Oracles | Chainlink USDC/USD and ETH/USD feeds on Ethereum | collateral valuation for credit lines |
| Multisig | Safe | the treasury Safe and its signer console |

Contacts and service levels are kept by vendor management, not in this repository.
