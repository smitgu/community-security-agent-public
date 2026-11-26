import express from 'express'
import helmet from 'helmet'
import cookieParser from 'cookie-parser'
import { rateLimit } from 'express-rate-limit'
import { authRouter, requireSession } from './auth'
import { vouchersRouter } from './vouchers'

const app = express()

app.use(helmet())
app.use(cookieParser(process.env.COOKIE_SECRET))
app.use(express.json({ limit: '64kb' }))
app.use(express.urlencoded({ extended: false }))

app.use('/auth', rateLimit({ windowMs: 60_000, limit: 20 }), authRouter)
app.use('/vouchers', requireSession, vouchersRouter)
app.get('/healthz', (_req, res) => res.send('ok'))

app.listen(Number(process.env.PORT ?? 8080), () => console.log('portal up'))
