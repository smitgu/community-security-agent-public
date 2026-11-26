import "dotenv/config";
import { readdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import {
  ComputeBudgetProgram,
  Connection,
  Keypair,
  PublicKey,
  SystemProgram,
  Transaction,
  TransactionInstruction,
  sendAndConfirmTransaction,
} from "@solana/web3.js";
import bs58 from "bs58";

const USDC_MINT = new PublicKey("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v");
const USDC_DECIMALS = 6;
const TOKEN_PROGRAM_ID = new PublicKey("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");
const ASSOCIATED_TOKEN_PROGRAM_ID = new PublicKey("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL");

const BATCH_DIR = process.env.PAYOUT_BATCH_DIR ?? "/var/kairos/payout-batches";
const MAX_PAYOUT = toBaseUnits(process.env.MAX_PAYOUT_USDC ?? "25000");
const PRIORITY_FEE_MICROLAMPORTS = Number(process.env.PRIORITY_FEE_MICROLAMPORTS ?? "50000");
const POLL_MS = 30_000;

const connection = new Connection(process.env.SOLANA_RPC_URL!, "confirmed");
const payer = Keypair.fromSecretKey(bs58.decode(process.env.SOLANA_PAYOUT_KEYPAIR!));

type Payout = { payoutId: string; merchantId: string; recipient: string; amountUsdc: string };
type Batch = { batchId: string; approvedBy: string; payouts: Payout[] };

function log(event: string, fields: Record<string, unknown> = {}): void {
  console.log(JSON.stringify({ ts: new Date().toISOString(), event, ...fields }));
}

function toBaseUnits(amount: string): bigint {
  const [whole, frac = ""] = amount.trim().split(".");
  if (!/^\d+$/.test(whole) || !/^\d{0,6}$/.test(frac)) throw new Error(`bad amount: ${amount}`);
  return BigInt(whole) * 10n ** BigInt(USDC_DECIMALS) + BigInt(frac.padEnd(USDC_DECIMALS, "0"));
}

function usdcAccount(owner: PublicKey): PublicKey {
  return PublicKey.findProgramAddressSync(
    [owner.toBuffer(), TOKEN_PROGRAM_ID.toBuffer(), USDC_MINT.toBuffer()],
    ASSOCIATED_TOKEN_PROGRAM_ID,
  )[0];
}

function createUsdcAccountIdempotent(owner: PublicKey, account: PublicKey): TransactionInstruction {
  return new TransactionInstruction({
    programId: ASSOCIATED_TOKEN_PROGRAM_ID,
    keys: [
      { pubkey: payer.publicKey, isSigner: true, isWritable: true },
      { pubkey: account, isSigner: false, isWritable: true },
      { pubkey: owner, isSigner: false, isWritable: false },
      { pubkey: USDC_MINT, isSigner: false, isWritable: false },
      { pubkey: SystemProgram.programId, isSigner: false, isWritable: false },
      { pubkey: TOKEN_PROGRAM_ID, isSigner: false, isWritable: false },
    ],
    data: Buffer.from([1]), // CreateIdempotent
  });
}

function transferChecked(source: PublicKey, destination: PublicKey, amount: bigint): TransactionInstruction {
  const data = Buffer.alloc(10);
  data.writeUInt8(12, 0); // TransferChecked
  data.writeBigUInt64LE(amount, 1);
  data.writeUInt8(USDC_DECIMALS, 9);
  return new TransactionInstruction({
    programId: TOKEN_PROGRAM_ID,
    keys: [
      { pubkey: source, isSigner: false, isWritable: true },
      { pubkey: USDC_MINT, isSigner: false, isWritable: false },
      { pubkey: destination, isSigner: false, isWritable: true },
      { pubkey: payer.publicKey, isSigner: true, isWritable: false },
    ],
    data,
  });
}

async function pay(p: Payout): Promise<string> {
  const amount = toBaseUnits(p.amountUsdc);
  if (amount <= 0n || amount > MAX_PAYOUT) throw new Error(`amount out of range: ${p.amountUsdc}`);

  const recipient = new PublicKey(p.recipient);
  const destination = usdcAccount(recipient);
  const tx = new Transaction().add(
    ComputeBudgetProgram.setComputeUnitPrice({ microLamports: PRIORITY_FEE_MICROLAMPORTS }),
    createUsdcAccountIdempotent(recipient, destination),
    transferChecked(usdcAccount(payer.publicKey), destination, amount),
  );
  return sendAndConfirmTransaction(connection, tx, [payer], { commitment: "confirmed" });
}

async function processBatch(file: string): Promise<void> {
  const batch: Batch = JSON.parse(await readFile(file, "utf8"));
  const resultsFile = file.replace(/\.json$/, ".result.json");
  const results: Record<string, string> = await readFile(resultsFile, "utf8")
    .then((s) => JSON.parse(s))
    .catch(() => ({}));

  for (const p of batch.payouts) {
    if (results[p.payoutId]) continue;
    try {
      results[p.payoutId] = await pay(p);
      log("payout_sent", { batchId: batch.batchId, payoutId: p.payoutId, merchantId: p.merchantId, signature: results[p.payoutId] });
    } catch (err) {
      log("payout_failed", { batchId: batch.batchId, payoutId: p.payoutId, merchantId: p.merchantId, error: String(err) });
    }
    await writeFile(resultsFile, JSON.stringify(results, null, 2));
  }

  if (batch.payouts.every((p) => results[p.payoutId])) {
    await rename(file, `${file}.done`);
    log("batch_done", { batchId: batch.batchId, count: batch.payouts.length });
  }
}

async function main(): Promise<void> {
  log("worker_started", {
    payer: payer.publicKey.toBase58(),
    rpcHost: new URL(process.env.SOLANA_RPC_URL!).host,
    batchDir: BATCH_DIR,
  });
  for (;;) {
    const files = (await readdir(BATCH_DIR))
      .filter((f) => f.endsWith(".json") && !f.endsWith(".result.json"))
      .sort();
    for (const f of files) await processBatch(path.join(BATCH_DIR, f));
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
}

main().catch((err) => {
  log("worker_crashed", { error: String(err) });
  process.exit(1);
});
