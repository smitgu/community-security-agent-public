import { Contract, JsonRpcProvider, parseUnits } from 'ethers'
import pino from 'pino'
import limits from '../../../config/limits.json'
import { coSign, nextApprovedTransfer, markInTransit, inTransitToday } from './policy'

const log = pino()
const eth = new JsonRpcProvider(process.env.ETH_RPC_URL)

// Corvane bridge (lock-and-mint). ABI fragment from the vendor's integration guide.
const bridge = new Contract(
  process.env.CORVANE_BRIDGE_ADDRESS!,
  ['function deposit(address token, uint256 amount, uint32 dstChain, bytes32 recipient) returns (bytes32 messageId)'],
  eth,
)
const CORVANE_CHAIN = 7701

export async function relayOnce(): Promise<void> {
  const t = await nextApprovedTransfer()
  if (!t) return

  if (t.amountUsd > limits.corvane.max_transfer_usd) {
    log.warn({ id: t.id }, 'above single transfer cap')
    return
  }
  if ((await inTransitToday()) + t.amountUsd > limits.corvane.daily_in_transit_usd) {
    log.warn({ id: t.id }, 'daily in-transit cap reached')
    return
  }

  const tx = await bridge.deposit.populateTransaction(
    process.env.USDC_ADDRESS!,
    parseUnits(String(t.amountUsd), 6),
    CORVANE_CHAIN,
    t.recipient,
  )
  const signed = await coSign(tx) // MPC hot tier, policy engine co-signs
  const sent = await eth.broadcastTransaction(signed)
  await markInTransit(t.id, sent.hash, t.amountUsd)
  log.info({ id: t.id, hash: sent.hash }, 'deposited to Corvane bridge')
}
