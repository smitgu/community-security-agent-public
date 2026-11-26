import { useState } from 'react'
import { useStore } from '../store'
import { acknowledgeReceipt, type Relationship, useRelations } from '../relations'
import { RefChip } from './Refs'
import { utc } from '../decided'
import { count } from '../count'

/** Which way a link carries records, from this organization's side. */
function way(r: Relationship, l: NonNullable<Relationship['links']>[number], oid: string) {
  const other = l.from === oid ? l.toName : l.fromName
  if (r.direction === 'both') return `both ways with ${other}`
  const sending = (r.direction === 'forward') === (l.from === oid)
  return sending ? `your records to ${other}` : `${other}'s records to you`
}

const tlpClass = (t: string) => `tag tlp ${t.toLowerCase().replace('+', '-')}`

/** What a relationship grants its to-party, beyond the records that flow along it. */
const GRANT: Record<string, string> = {
  evidence: 'Grants the to-party your evidence on record (counts and dates, as a gap view against criteria) while it is in force; each read is in your history.',
  aggregates: 'Grants the to-party de-identified figures across the organizations on its links, none below the threshold.',
}

/** What reached this organization along a relationship that asks for a receipt (an order of its supervisor, a report
 *  under an engagement, an embargoed disclosure), waiting for a member to acknowledge it. The acknowledgement is
 *  recorded under the signed-in person. */
export function Receipts() {
  const oid = useStore((s) => s.orgId)
  const push = useStore((s) => s.pushToast)
  const rel = useRelations()
  const [busy, setBusy] = useState<string | null>(null)
  if (!oid || !rel?.receipts.length) return null
  const name = (id: string) => rel.relationships.find((r) => r.id === id)?.name ?? id
  const ack = async (record: string) => {
    setBusy(record)
    try {
      await acknowledgeReceipt(oid, record)
      push('Receipt acknowledged, under your name', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="share-panel receipts" role="region" aria-label="Receipts to acknowledge">
      <div className="sp-h">
        {rel.receipts.length === 1 ? 'A receipt to acknowledge' : `${rel.receipts.length} receipts to acknowledge`}
      </div>
      {rel.receipts.map((r) => (
        <div key={r.record} className="share-card ready">
          <div className="sc-h">
            <span className={tlpClass(r.tlp)}>TLP:{r.tlp}</span>
            <b>{r.title}</b>
            <span className="muted">
              reached you along {r.acknowledge.map(name).join(', ')}, which asks that its receipt be acknowledged
            </span>
          </div>
          <div className="sc-act">
            {r.items?.[0] && <RefChip b={{ ref: r.items[0], kind: 'record' }} />}
            <button className="btn primary sm" disabled={!!busy} onClick={() => ack(r.record)}>
              {busy === r.record ? <span className="spin" /> : null} Acknowledge receipt
            </button>
          </div>
        </div>
      ))}
    </div>
  )
}

function when(r: Relationship) {
  const parts = []
  if (r.valid_from) parts.push(`from ${utc(r.valid_from)}`)
  if (r.release_at) parts.push(`released to every member as GREEN at ${utc(r.release_at)}`)
  else if (r.valid_until) parts.push(`until ${utc(r.valid_until)}`)
  return parts.join(', ')
}

/** The relationships this organization's records flow along, as the registry says: those Orrery derives from its data
 *  (whom each connects), and those an administrator or the parties created that it is a party to, with the other
 *  party. Another organization's links are never shown. */
export function RelationshipsList() {
  const oid = useStore((s) => s.orgId)
  const rel = useRelations()
  const [open, setOpen] = useState(false)
  if (!oid || !rel) return null
  const listed = rel.relationships.filter((r) => !r.derived)
  return (
    <div className="share-panel relations">
      <button className="linkish sp-h" aria-expanded={open} onClick={() => setOpen(!open)}>
        Whom your records reach · {count(rel.relationships.length, 'relationship')}{listed.length ? `, ${listed.length} with named parties` : ''}
      </button>
      {open && (
        <div className="sc-body">
          {rel.relationships.map((r) => (
            <div key={r.id} className="sc-item">
              <b>{r.name}</b>{' '}
              {r.derived ? (
                <span className="muted">— {r.connects}</span>
              ) : (
                <span className="muted">
                  — {(r.links ?? []).map((l) => way(r, l, oid)).join('; ')}
                  {r.about?.length ? `, about ${r.about.join(', ')}` : ''}
                </span>
              )}{' '}
              {r.tlp.map((t) => (
                <span key={t} className={tlpClass(t)}>
                  {t}
                </span>
              ))}
              {when(r) && <span className="muted"> · {when(r)}</span>}
              {r.acknowledge && <span className="muted"> · receipt acknowledged by each recipient</span>}
              {(r.grants ?? []).map((g) => (
                <div key={g} className="muted sc-note">
                  {GRANT[g] ?? g}
                  {g === 'evidence' && r.reads ? ` Read ${r.reads.reads} time${r.reads.reads === 1 ? '' : 's'}${r.reads.last ? `, last ${utc(r.reads.last)}` : ''}.` : ''}
                </div>
              ))}
              {r.note && <div className="muted sc-note">{r.note}</div>}
            </div>
          ))}
          <div className="muted sc-note">
            The deployment's operator keeps these relationships; a record you publish reaches its TLP's recipients along them,
            and always you.
          </div>
        </div>
      )}
    </div>
  )
}
