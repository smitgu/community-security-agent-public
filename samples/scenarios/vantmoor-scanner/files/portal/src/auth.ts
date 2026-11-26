import { NextFunction, Request, Response, Router } from 'express'
import { issueSession, readSession, verifyMerchantLogin } from './sessions'

export const authRouter = Router()

// Merchants arrive from emailed links such as /auth/login?returnTo=/vouchers/8812
authRouter.post('/login', async (req: Request, res: Response) => {
  const merchant = await verifyMerchantLogin(String(req.body.email ?? ''), String(req.body.password ?? ''))
  if (!merchant) return res.status(401).send('invalid credentials')
  issueSession(res, merchant.id)

  const returnTo = String(req.query.returnTo ?? '/vouchers')
  // only same-site paths may be used to come back
  if (returnTo.startsWith('/')) {
    return res.redirect(returnTo)
  }
  return res.redirect('/vouchers')
})

authRouter.get('/logout', (req: Request, res: Response) => {
  res.clearCookie('vm_session')
  res.redirect(String(req.query.next ?? '/'))
})

export function requireSession(req: Request, res: Response, next: NextFunction) {
  const s = readSession(req)
  if (!s) return res.status(401).send('sign in first')
  res.locals.merchantId = s.merchantId
  next()
}
