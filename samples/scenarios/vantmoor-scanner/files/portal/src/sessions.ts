import { Request, Response } from 'express'
import { createHash, timingSafeEqual } from 'node:crypto'
import { db } from './db'

export async function verifyMerchantLogin(email: string, password: string): Promise<{ id: string } | null> {
  const row = await db.oneOrNone('select id, pw_hash, pw_salt from merchants where email = $1', [email.toLowerCase()])
  if (!row) return null
  const h = createHash('sha256').update(row.pw_salt + password).digest()
  return timingSafeEqual(h, Buffer.from(row.pw_hash, 'hex')) ? { id: row.id } : null
}

export function issueSession(res: Response, merchantId: string) {
  res.cookie('vm_session', merchantId, { signed: true, httpOnly: true, secure: true, sameSite: 'lax', maxAge: 8 * 3600_000 })
}

export function readSession(req: Request): { merchantId: string } | null {
  const id = req.signedCookies?.vm_session
  return typeof id === 'string' && id ? { merchantId: id } : null
}
