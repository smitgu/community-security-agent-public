import { useState } from 'react'
import { useStore } from '../store'
import type { Verification } from '../types'

const day = (iso?: string) => (iso ? iso.slice(0, 10) : '')

/** What a published result is: counted or not (its provider was on the community's trusted verifier list for its target
 *  when it was published, or why not), and whether it is its provider's own declaration about what it operates or
 *  maintains (first party), as its provider's own profile named it when it published. Verified is said only of a
 *  counted result of another party; one whose relation was not recorded says so. */
export function VerifiedTag({ v }: { v?: Verification | null }) {
  const counted = v?.status === 'verified'
  const first = v?.first_party === true
  const word = first ? `declaration · ${counted ? 'counted' : 'not on the list'}` : counted ? 'verified' : 'not on the list'
  const title = [
    first && "Its provider's own declaration about what it operates or maintains (first party).",
    counted
      ? `Counted: its provider is on the community's trusted verifier list for this target (since ${day(v?.since)})${v?.basis ? `: ${v.basis}` : ''}.`
      : `${v?.why ?? 'No verdict was kept with it'}. Not counted: it does not answer the need and is not a contribution.`,
    v?.first_party === false &&
      "Its provider's own profile did not name this target among what it operates or maintains when it published.",
    v?.first_party === null && 'Whether its provider operates or maintains this target was not recorded (published before Orrery 0.3.0).',
  ].filter(Boolean).join(' ')
  return (
    <span className={`tag ${counted ? 'verified' : 'unverified'}`} title={title}>
      {word}
    </span>
  )
}

/** Who can answer what: the community's trusted verifier list, as every member sees it (who approved each entry stays with
 *  the deployment's operator, who keeps the list). */
export function TrustedList({ target, open: initial = false }: { target?: string; open?: boolean }) {
  const all = useStore((s) => s.community?.trusted)
  const [open, setOpen] = useState(initial)
  if (!all) return null
  const list = target ? all.filter((t) => t.targets.some((x) => x.id === target)) : all
  return (
    <div className="share-panel trusted-list">
      <button className="linkish sp-h" aria-expanded={open} onClick={() => setOpen(!open)}>
        Who can answer what · {list.length} trusted verifier{list.length === 1 ? '' : 's'}
      </button>
      {open && (
        <div className="sc-body">
          {!list.length && <div className="muted sc-note">No provider is on the community's trusted verifier list{target ? ' for it' : ''} yet: results are published, none is counted.</div>}
          {list.map((t) => (
            <div key={t.verifier} className="sc-item">
              <b>{t.name}</b> <span className="muted">— {t.targets.map((x) => x.name).join(', ')}</span>
              <span className="muted">
                {' '}
                · {t.inEffect ? `since ${day(t.since)}` : `from ${day(t.since)}`}
                {t.until ? ` until ${day(t.until)}` : ''}
              </span>
              {t.basis && <div className="muted sc-note">{t.basis}</div>}
            </div>
          ))}
          <div className="muted sc-note">
            The deployment's operator keeps this list. Any member may publish a result about what its profile covers; the list
            says whose results the community counts, for which targets. A result from a provider listed for its target,
            published while it is listed, is counted: it answers the need while it is open (a partial result, only the part
            it covers) and, for a need another organization asked, is recorded as a verification contribution (once per
            provider and need). A result about what its provider operates or maintains, as its provider's own profile says,
            is that provider's own declaration (first party), counted or not like any other. Any other result is published
            as not on the list for its target: it is not a contribution and the need stays open.
          </div>
        </div>
      )}
    </div>
  )
}
