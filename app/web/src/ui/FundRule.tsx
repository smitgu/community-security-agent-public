import { useEffect, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import type { ContributionType, FundRuleText, OrgFund } from '../types'

/** A share of a quarter's fund, as the screens show it: a percentage, never an amount. */
export const fundPct = (x?: number | null) => (x ? `${(100 * x).toFixed(x < 0.1 ? 1 : 0)}%` : '0%')

/** A kind of contribution in words: the rule's own, else its id. */
export const kindName = (rule: FundRuleText | undefined, kind: ContributionType) => rule?.types[kind] ?? kind

/** The verification fund's rule as the server says it, wherever a kind of contribution or a share shows: provisional,
 *  in words (``fund_rule.RULE_TEXT``, never written on the screen itself). Without a rule given, the community's. */
export function FundRule({ rule }: { rule?: FundRuleText }) {
  const community = useStore((s) => s.community?.fund_rule)
  const r = rule ?? community
  if (!r) return null
  return (
    <div className="fund-rule">
      {r.text}
    </div>
  )
}

/** The verification fund as the organization acted for sees it, at the top of Share: its own contributions this quarter
 *  by kind (confirmed, waiting for the operator, refused) and its share of the quarter's fund so far, if the quarter
 *  closed now; each kind's confirmed count across the community and the kinds left unspent; the share each closed
 *  quarter gave it. Percentages only, never an amount, under the provisional rule. Read again when the community
 *  changes (a disclosure, a publication). */
export function FundBox() {
  const oid = useStore((s) => s.orgId)
  const community = useStore((s) => s.community)
  const [fund, setFund] = useState<OrgFund | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (!oid) return
    let live = true
    api
      .get<OrgFund>(`/orgs/${oid}/fund`)
      .then((f) => live && (setFund(f), setError(null)))
      .catch((e) => live && setError(String(e.message ?? e)))
    return () => {
      live = false
    }
  }, [oid, community])
  if (error) return <div className="fund-box mp-err">The verification fund could not be read: {error}</div>
  if (!fund) return null
  const q = fund.quarter
  const closed = [...new Set(fund.ledger.map((x) => x.quarter))].filter((x) => x !== q.quarter)
  return (
    <div className="fund-box" aria-label="Verification fund">
      <div className="fb-h">
        Verification fund · {q.quarter} · provisional rule
      </div>
      <div className="fb-yours">
        <b>{fundPct(q.your_share)}</b>{' '}
        <span className="muted">
          of the quarter's fund for your confirmed contributions{q.closed ? ', as the quarter closed' : ' so far, if the quarter closed now'}
        </span>
      </div>
      <ul className="fb-kinds">
        {q.kinds.map((k) => (
          <li key={k.type}>
            <b>{kindName(fund.fund_rule, k.type)}</b>{' '}
            <span className="muted">
              {k.share == null ? '' : `(${fundPct(k.share)} of the quarter's fund) · `}yours: {k.yours?.confirmed ?? 0} confirmed, {k.yours?.pending ?? 0}{' '}
              waiting for the operator, {k.yours?.refused ?? 0} refused · the community: {k.confirmed} confirmed
              {k.unspent ? ' · none confirmed: its part is unspent' : ''}
            </span>
          </li>
        ))}
      </ul>
      {q.before_fund && (
        <div className="muted fb-closed">
          The fund starts in {fund.since}: {q.quarter} is before it, and its contributions have no share.
        </div>
      )}
      {closed.map((cq) => (
        <div key={cq} className="muted fb-closed">
          {cq}: {fundPct(fund.ledger.filter((x) => x.quarter === cq).reduce((a, x) => a + x.share, 0))} of its fund, as it
          closed
        </div>
      ))}
      <FundRule rule={fund.fund_rule} />
    </div>
  )
}
