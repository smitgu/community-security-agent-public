import pg from "pg";
import {
  type Address,
  type Hex,
  createPublicClient,
  decodeFunctionData,
  erc20Abi,
  getAddress,
  http,
} from "viem";
import { mainnet } from "viem/chains";

const CONFIRMATIONS = 2n;
const POLL_INTERVAL_MS = 6_000;
const ADDRESS_REFRESH_MS = 60_000;

const TOKENS: Record<Address, "USDC" | "USDT"> = {
  "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48": "USDC",
  "0xdAC17F958D2ee523a2206206994597C13D831ec7": "USDT",
};

// ETH_RPC_URL points at our own node (http://eth-node:8545); see docs/runbook.md "RPC policy".
const client = createPublicClient({ chain: mainnet, transport: http(process.env.ETH_RPC_URL) });
const db = new pg.Pool({ connectionString: process.env.DATABASE_URL, max: 4 });

let depositAddresses = new Map<string, string>(); // lowercase address -> customer_id
let addressesLoadedAt = 0;

function log(event: string, fields: Record<string, unknown> = {}): void {
  console.log(JSON.stringify({ ts: new Date().toISOString(), event, ...fields }));
}

async function refreshDepositAddresses(): Promise<void> {
  const { rows } = await db.query<{ address: string; customer_id: string }>(
    "SELECT address, customer_id FROM deposit_addresses WHERE chain = 'ethereum' AND active",
  );
  depositAddresses = new Map(rows.map((r) => [r.address.toLowerCase(), r.customer_id]));
  addressesLoadedAt = Date.now();
}

function decodeTokenCall(input: Hex): { recipient: Address; amount: bigint } | null {
  try {
    const call = decodeFunctionData({ abi: erc20Abi, data: input });
    // USDT and USDC have no transfer fee, so the calldata amount equals the received amount.
    if (call.functionName === "transfer") return { recipient: call.args[0], amount: call.args[1] };
    if (call.functionName === "transferFrom") return { recipient: call.args[1], amount: call.args[2] };
  } catch {
    // approve(), permit() and anything else we don't credit
  }
  return null;
}

async function processBlock(blockNumber: bigint): Promise<void> {
  const block = await client.getBlock({ blockNumber, includeTransactions: true });
  const conn = await db.connect();
  try {
    await conn.query("BEGIN");
    for (const tx of block.transactions) {
      if (!tx.to) continue;
      const token = TOKENS[getAddress(tx.to)];
      if (!token) continue;

      const call = decodeTokenCall(tx.input);
      if (!call) continue;
      const customerId = depositAddresses.get(call.recipient.toLowerCase());
      if (!customerId) continue;

      const receipt = await client.getTransactionReceipt({ hash: tx.hash });
      if (receipt.status !== "success") continue;

      const inserted = await conn.query(
        `INSERT INTO deposits (chain, tx_hash, block_number, customer_id, deposit_address, token, amount_base_units)
         VALUES ('ethereum', $1, $2, $3, $4, $5, $6)
         ON CONFLICT (chain, tx_hash) DO NOTHING`,
        [tx.hash, blockNumber.toString(), customerId, call.recipient.toLowerCase(), token, call.amount.toString()],
      );
      if (inserted.rowCount === 1) {
        await conn.query(
          `INSERT INTO ledger_entries (customer_id, kind, asset, amount_base_units, ref)
           VALUES ($1, 'deposit_credit', $2, $3, $4)`,
          [customerId, token, call.amount.toString(), tx.hash],
        );
        log("deposit_credited", { customerId, token, amount: call.amount.toString(), txHash: tx.hash });
      }
    }
    await conn.query("UPDATE monitor_cursor SET last_block = $1 WHERE chain = 'ethereum'", [blockNumber.toString()]);
    await conn.query("COMMIT");
  } catch (err) {
    await conn.query("ROLLBACK");
    throw err;
  } finally {
    conn.release();
  }
}

async function main(): Promise<void> {
  await refreshDepositAddresses();
  const { rows } = await db.query<{ last_block: string }>(
    "SELECT last_block FROM monitor_cursor WHERE chain = 'ethereum'",
  );
  let cursor = BigInt(rows[0].last_block);
  log("monitor_started", { cursor: cursor.toString(), confirmations: Number(CONFIRMATIONS), addresses: depositAddresses.size });

  for (;;) {
    if (Date.now() - addressesLoadedAt > ADDRESS_REFRESH_MS) await refreshDepositAddresses();

    const head = await client.getBlockNumber();
    while (cursor < head - CONFIRMATIONS) {
      cursor += 1n;
      await processBlock(cursor);
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
  }
}

main().catch((err) => {
  log("monitor_crashed", { error: String(err) });
  process.exit(1);
});
