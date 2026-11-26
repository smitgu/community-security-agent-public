import { Fragment, useEffect, useState } from 'react'
import { api } from '../api'
import { utc } from '../decided'

/** One value replaced before a draft leaves the organization (the mapping stays with the organization). */
export type Replacement = { placeholder: string; type: string; value: string; source: string; where: string[] }
type View = {
  title?: string
  summary?: string
  scope?: string
  impact?: string
  what_stopped_it?: string
  remedy?: string
  indicators?: { type: string; value: string; note: string }[]
  share?: { what: string; answers: string }[]
  commitments?: { path: string; sha256: string }[]
}
/** The embargo an advisory is published under (a coordinated disclosure): held, its parties first and every member as
 *  GREEN at ``release_at``; or why it is not (published at its TLP to its named recipients only, never released). */
export type Embargo = { relationship: string; name: string; release_at?: string | null; held: boolean; parties?: string[]; why?: string }
export type Outgoing = {
  tlp: string
  // the TLP whose replacements were applied: GREEN for an advisory held under an embargo, which every member reads at
  // its release as written
  prepared_as: string
  view: View
  replacements: Replacement[]
  kinds: string[]
  engine: string
  note: string
  // Explain when name detection was unavailable. The share may still go ahead.
  warning?: string
  digest: string
  embargo?: Embargo
}

const KIND: Record<string, string> = {
  NAME: 'internal name',
  HOST: 'internal host',
  ACCOUNT: 'account, role or key alias',
  ADDRESS: 'your on-chain address',
  PERSON: 'person',
  FILE: 'your file',
  TERM: 'confidential term',
  SECRET: 'secret',
}
// what the team may choose to share after all: not secrets, not its own confidential terms
const KEEPABLE = (r: Replacement) => r.type !== 'SECRET' && r.type !== 'TERM'

/** A text as it will be published, with each placeholder marked (its value shows on hover, to the team only), and
 *  each marker of a value removed without a copy (``[[SECRET]]``). */
export function Placed({ text, reps }: { text?: string; reps: Replacement[] }) {
  if (!text) return null
  const by = new Map(reps.map((r) => [r.placeholder, r]))
  return (
    <>
      {text.split(/(\[\[[A-Z0-9_]+(?::\d+)?\]\])/).map((part, i) => {
        const r = by.get(part)
        return /^\[\[[A-Z0-9_]+(?::\d+)?\]\]$/.test(part) ? (
          <mark
            key={i}
            className="ph"
            title={
              !/:\d+\]\]$/.test(part)
                ? `${KIND[r?.type ?? 'SECRET'] ?? r?.type}, removed; no copy is kept`
                : r
                  ? `${r.value} — ${KIND[r.type] ?? r.type}; stays with you`
                  : 'replaced'
            }
          >
            {part}
          </mark>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        )
      })}
    </>
  )
}

/** The replaced values: what each placeholder stands for, where it was found, and (for a draft) a way to share
 *  one on purpose. */
export function ReplacedList({ reps, keep, onKeep }: { reps: Replacement[]; keep?: string[]; onKeep?: (value: string, on: boolean) => void }) {
  if (!reps.length && !keep?.length) return <div className="muted sc-note">Nothing internal found to replace at this TLP.</div>
  return (
    <div className="ph-list">
      {reps.map((r) => (
        <div key={r.placeholder} className="ph-row">
          <mark className="ph">{r.placeholder}</mark>
          <span>
            ← {r.value} <span className="muted">· {KIND[r.type] ?? r.type} · {r.source}</span>
          </span>
          {onKeep && KEEPABLE(r) && (
            <button className="linkish" title="Share this value as it is" onClick={() => onKeep(r.value, true)}>
              share it as it is
            </button>
          )}
        </div>
      ))}
      {onKeep &&
        (keep ?? []).map((v) => (
          <div key={`keep:${v}`} className="ph-row">
            <span>
              {v} <span className="muted">· shared as it is, by your choice</span>
            </span>
            <button className="linkish" onClick={() => onKeep(v, false)}>
              replace it again
            </button>
          </div>
        ))}
    </div>
  )
}

/** What a share draft will actually publish once approved: the draft as it leaves the organization under its TLP,
 *  with what is internal replaced by placeholders, and what was replaced. ``onReady`` gets the preview's digest:
 *  approving sends it back, so what is published is what was shown. */
export function OutgoingPreview({
  oid,
  sid,
  version,
  keep,
  onKeep,
  onReady,
}: {
  oid: string
  sid: string
  version: string
  keep: string[]
  onKeep: (value: string, on: boolean) => void
  onReady: (o: Outgoing | null) => void
}) {
  const [o, setO] = useState<Outgoing | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    setErr(null)
    api
      .get<Outgoing>(`/orgs/${oid}/shares/${sid}/outgoing`)
      .then((d) => {
        if (!live) return
        setO(d)
        onReady(d)
      })
      .catch((e) => {
        if (!live) return
        setErr(e.message)
        onReady(null)
      })
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [oid, sid, version])
  if (err) return <div className="mp-err">What will be shared could not be prepared: {err}</div>
  if (!o) return <div className="muted sc-note">Preparing what will be shared…</div>
  const v = o.view
  const e = o.embargo
  return (
    <div className="outgoing">
      <div className="k">
        What will actually be shared · TLP:{o.tlp}
        {e?.held ? `, then TLP:GREEN to every member from ${utc(e.release_at)}` : ''}
      </div>
      {e && (
        <div className={e.held ? 'muted sc-note' : 'mp-err'} role="note" aria-label="Embargo">
          {e.held
            ? `Held under ${e.name}: it reaches ${(e.parties ?? []).join(', ') || 'the embargo’s parties'} and the organizations that depend on what it is about first, then every member at the release, exactly as shown here. So it is prepared as every member will read it (TLP:GREEN’s replacements).`
            : `Not held under ${e.name}: ${e.why}. It is published at TLP:${o.tlp} to its named recipients only, and never released.`}
        </div>
      )}
      {v.title && (
        <div className="sc-line">
          <b>
            <Placed text={v.title} reps={o.replacements} />
          </b>
        </div>
      )}
      {v.summary && (
        <div className="sc-sum">
          <Placed text={v.summary} reps={o.replacements} />
        </div>
      )}
      {v.what_stopped_it && (
        <div className="sc-line">
          What stopped it: <Placed text={v.what_stopped_it} reps={o.replacements} />
        </div>
      )}
      {v.remedy && (
        <div className="sc-line">
          What others can do: <Placed text={v.remedy} reps={o.replacements} />
        </div>
      )}
      {v.scope && (
        <div className="sc-line">
          Scope: <Placed text={v.scope} reps={o.replacements} />
        </div>
      )}
      {!!v.indicators?.length && (
        <div className="sc-ind">
          {v.indicators.map((i, j) => (
            <code key={j}>
              {i.type}: <Placed text={i.value} reps={o.replacements} />
              {i.note ? (
                <>
                  {' '}
                  (<Placed text={i.note} reps={o.replacements} />)
                </>
              ) : null}
            </code>
          ))}
        </div>
      )}
      {!!v.share?.length && (
        <div className="sc-line">
          Shared facts:{' '}
          {v.share.map((s, j) => (
            <span key={j}>
              {j ? '; ' : ''}
              <Placed text={s.what} reps={o.replacements} />
            </span>
          ))}
        </div>
      )}
      {!!v.commitments?.length && (
        <div className="muted sc-note">
          SHA-256 of {v.commitments.length} cited file(s):{' '}
          {v.commitments.map((c, j) => (
            <span key={j}>
              {j ? ', ' : ''}
              <Placed text={c.path} reps={o.replacements} /> {c.sha256.slice(0, 12)}…
            </span>
          ))}
        </div>
      )}
      <div className="k" style={{ marginTop: 8 }}>
        Replaced before it leaves ({o.replacements.length}) · stays with you
      </div>
      <ReplacedList reps={o.replacements} keep={keep} onKeep={onKeep} />
      {o.warning && <div className="sc-warn" role="status">{o.warning}</div>}
      <div className="muted sc-note">
        {o.note || `Replaced by ${o.engine}`}
      </div>
    </div>
  )
}
