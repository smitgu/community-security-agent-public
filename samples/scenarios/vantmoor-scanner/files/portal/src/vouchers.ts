import { Router } from 'express'
import { db } from './db'

export const vouchersRouter = Router()

vouchersRouter.get('/', async (_req, res) => {
  const rows = await db.any(
    'select id, amount_usdc, expiry, status from vouchers where merchant_id = $1 order by created_at desc limit 200',
    [res.locals.merchantId],
  )
  res.json(rows)
})

// The merchant downloads the issuer signature and Merkle proof, then redeems on-chain.
vouchersRouter.get('/:id/redemption', async (req, res) => {
  const v = await db.oneOrNone(
    'select amount_usdc, expiry, signature, proof from vouchers where id = $1 and merchant_id = $2',
    [req.params.id, res.locals.merchantId],
  )
  if (!v) return res.status(404).send('not found')
  res.json({ amount: v.amount_usdc, expiry: v.expiry, signature: v.signature, proof: v.proof })
})
