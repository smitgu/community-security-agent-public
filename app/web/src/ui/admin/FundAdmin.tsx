import { useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import type { AdminFund, ContributionRecord, ContributionType } from '../../types'
import { FundRule, fundPct, kindName } from '../FundRule'
import { Problem, Reading } from './common'
import { useAdmin, when } from './read'

type Row = AdminFund['contributions'][number]
const RECORD: Record<Row['record']['kind'], string> = { need: 'a disclosed need', result: 'a result', report: 'a report or advisory' }

/** What a contribution is reviewed by, besides its kind: of a result, its relation to what it is about, what it found and
 *  whether the need was answered already; of a report or advisory, its kind and targets; and the record's TLP. */
function facts(r: ContributionRecord): string {
  const out: string[] = []
  if (r.kind === 'result') {
    out.push(r.first_party ? "its provider's own declaration (first party)" : r.first_party === false
      ? "not its provider's own declaration" : 'whether its provider operates or maintains it was not recorded')
    if (r.result) out.push(`result: ${r.result}`)
    if (r.after_answered) out.push('published after the need was answered')
  }
  if (r.kind === 'report') {
    if (r.report_kind) out.push(r.report_kind)
    if (!r.restricted) out.push(r.targets?.length ? `about ${r.targets.join(', ')}` : 'about no named target')
  }
  if (r.tlp) out.push(`TLP:${r.tlp}`)
  return out.join(' · ')
}

/** The verification fund, as its operator reviews it: a quarter's contributions, each with its kind, the record it is on
 *  and what it is reviewed by, and its contributor as the members see it (an anonymous asker stays anonymous here too; of
 *  a record shared with its audience only, which the operator is not, its kind and TLP alone), confirmed, changed (with
 *  why, and the obligation or agreement when it becomes required) or refused (with why); each kind's counts and share of
 *  the quarter's fund, and what is unspent, under the fund's provisional rule. A quarter is closed once it is over and
 *  none of its contributions waits: its ledger is written then, and it changes no more. A quarter before the fund's first
 *  has no share, and is neither reviewed nor closed. Each review and closing is in the platform's history under your
 *  name. */
export function FundAdmin() {
  const [quarter, setQuarter] = useState('')
  const { data, error, reload } = useAdmin<AdminFund>(`/admin/fund${quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''}`)
  const push = useStore((s) => s.pushToast)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (error) return <Problem text={`The verification fund could not be read: ${error}`} />
  if (!data) return <Reading what="the verification fund" />
  const q = data.quarter
  const closable = !!q.over && !q.closed && !q.pending && !q.before_fund
  const close = async () => {
    setBusy(true)
    setProblem(null)
    try {
      await api.post(`/admin/fund/quarters/${encodeURIComponent(q.quarter)}/close`)
      push(`${q.quarter} is closed: its ledger is written`, 'good')
      reload()
    } catch (e: any) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <p className="admin-note">
        {data.name} ({data.funded_by}), from {data.since}. Each contribution counts once you confirm its kind; change its kind
        or refuse it, saying why. Its organization sees your review, never who gave it; no other member sees either.
      </p>
      <FundRule rule={data.fund_rule} />
      <div className="admin-actions">
        <select aria-label="Quarter" value={q.quarter} onChange={(e) => setQuarter(e.target.value)}>
          {data.quarters.map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
        </select>
        <button className="btn sm primary" disabled={!closable || busy} onClick={close}
          title={q.closed ? 'Closed already' : q.before_fund ? `Before the fund's first quarter (${data.since}): its contributions have no share`
            : !q.over ? 'A quarter is closed once it is over' : q.pending ? 'Review every contribution first' : undefined}>
          Close the quarter
        </button>
        <span className="muted">
          {q.closed
            ? `closed ${when(q.closed.at)} under ${q.closed.rule}`
            : q.before_fund
              ? "before the fund's first quarter: no share of a fund, and nothing to review"
              : `${q.over ? 'over' : 'not over yet'} · ${q.pending ?? 0} waiting for your review`}
        </span>
      </div>
      <Problem text={problem} />
      <table className="admin-table" aria-label="Kinds of contribution">
        <thead>
          <tr>
            <th>Kind</th>
            <th>Share of the quarter's fund</th>
            <th>Confirmed</th>
            <th>Waiting</th>
            <th>Refused</th>
            <th>Each confirmed one</th>
          </tr>
        </thead>
        <tbody>
          {q.kinds.map((k) => (
            <tr key={k.type}>
              <td>{kindName(data.fund_rule, k.type)}</td>
              <td>{k.share == null ? '—' : fundPct(k.share)}</td>
              <td>{k.confirmed}</td>
              <td>{k.pending ?? 0}</td>
              <td>{k.refused ?? 0}</td>
              <td>{k.share == null ? '—' : k.each == null ? 'none: its part is unspent' : fundPct(k.each)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!data.contributions.length && <div className="muted admin-note">No contribution was recorded in {q.quarter}.</div>}
      <div className="admin-list">
        {data.contributions.map((c) => (
          <Contribution key={c.id} c={c} data={data} locked={!!q.closed || !!q.before_fund} onDone={reload} />
        ))}
      </div>
    </>
  )
}

/** One contribution: what it is, and the operator's review of it while its quarter is open. */
function Contribution({ c, data, locked, onDone }: { c: Row; data: AdminFund; locked: boolean; onDone: () => void }) {
  const [changing, setChanging] = useState<'change' | 'refuse' | null>(null)
  const [kind, setKind] = useState<ContributionType>(c.type)
  const [why, setWhy] = useState('')
  const [basis, setBasis] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const counted = c.review?.status === 'confirmed' ? c.review.type : null
  const named = c.review?.basis ?? c.basis
  // confirmed as required, it names the obligation or agreement that requires it, unless it names one already
  const needsBasis = changing === 'change' && kind === 'required' && !c.basis
  const send = async (body: object) => {
    setProblem(null)
    try {
      await api.put(`/admin/fund/contributions/${encodeURIComponent(c.id)}`, body)
      setChanging(null)
      setWhy('')
      setBasis('')
      onDone()
    } catch (e: any) {
      setProblem(e.message)
    }
  }
  return (
    <div className="admin-card" aria-label={`Contribution ${c.id}`}>
      <div className="ac-h">
        <b>{kindName(data.fund_rule, c.type)}</b>{' '}
        <span className="muted">
          · {RECORD[c.record.kind]}:{' '}
          {c.record.restricted ? `TLP:${c.record.tlp}, shared with its audience only: not shown to you` : c.record.title}
        </span>
      </div>
      <div className="ac-b">
        <div>
          {c.from ? `from ${c.from} · ` : ''}recorded {when(c.at)} <span className="muted mono">{c.id}</span>
        </div>
        <div className="muted">{facts(c.record)}</div>
        {named && <div>required by: {named}</div>}
        <div>
          {c.review
            ? `${c.review.status}${counted && counted !== c.type ? ` as ${kindName(data.fund_rule, counted)}` : ''} by ${c.review.by?.name ?? 'no one on record'} at ${when(c.review.at)}${c.review.why ? `: ${c.review.why}` : ''}`
            : 'waiting for your review'}
          {c.share != null ? ` · ${fundPct(c.share)} of the quarter's fund` : ''}
        </div>
      </div>
      <Problem text={problem} />
      {!locked && (
        <div className="ac-act">
          <button className="btn sm primary" onClick={() => send({ status: 'confirmed' })}>Confirm</button>
          <button className="btn sm" onClick={() => setChanging('change')}>Change kind</button>
          <button className="btn sm ghost" onClick={() => setChanging('refuse')}>Refuse</button>
        </div>
      )}
      {changing && (
        <div className="admin-form" role="form" aria-label={changing === 'change' ? 'Change its kind' : 'Refuse it'}>
          {changing === 'change' && (
            <select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value as ContributionType)}>
              {Object.keys(data.fund_rule.types).map((k) => (
                <option key={k} value={k}>
                  {kindName(data.fund_rule, k as ContributionType)}
                </option>
              ))}
            </select>
          )}
          <input type="text" aria-label="Why" maxLength={400} value={why} onChange={(e) => setWhy(e.target.value)} placeholder="why" />
          {needsBasis && (
            <input type="text" aria-label="Which obligation or agreement" maxLength={300} value={basis}
              onChange={(e) => setBasis(e.target.value)} placeholder="which obligation or agreement requires it" />
          )}
          <button className="btn sm primary" disabled={!why.trim() || (needsBasis && !basis.trim())}
            onClick={() => send(changing === 'change' ? { status: 'confirmed', type: kind, why, ...(needsBasis ? { basis } : {}) }
              : { status: 'refused', why })}>
            {changing === 'change' ? 'Confirm as this kind' : 'Refuse it'}
          </button>
          <button className="btn sm ghost" onClick={() => setChanging(null)}>Cancel</button>
        </div>
      )}
    </div>
  )
}
