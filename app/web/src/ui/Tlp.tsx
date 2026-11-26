import { useState } from 'react'
import { type ReachKind, reachText, useRelations } from '../relations'

// what a recipient may do with each label (TLP 2.0); whom Orrery sends it to is the relationships registry's
const LEVELS: [string, string][] = [
  ['CLEAR', 'No limit on disclosure.'],
  ['GREEN', 'The recipient may share it within its community, not publicly.'],
  ['AMBER', 'The recipient may share it within its organization and its clients, on a need-to-know basis.'],
  ['AMBER+STRICT', 'The recipient may share it only within its own organization.'],
  ['RED', 'For the named recipients only, not to be passed on.'],
]

export const TLPS = LEVELS.map(([l]) => l)

/** TLP 2.0 (FIRST): what each label allows, and whom Orrery sends a record of `kind` with it to, as the relationships
 *  of this community say now (the server's `relationships.reach`). */
export function TlpLegend({ compact = false, kind = 'report' }: { compact?: boolean; kind?: ReachKind }) {
  const [open, setOpen] = useState(false)
  const rel = useRelations()
  return (
    <span className="tlp-legend">
      <button className="linkish" onClick={() => setOpen(!open)}>
        {compact ? 'TLP?' : 'What the TLP labels mean'}
      </button>
      {open && (
        <div className="tlp-pop glass strong" onClick={() => setOpen(false)}>
          <div className="tl-h">Traffic Light Protocol 2.0 (FIRST)</div>
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>Label</th>
                  <th>What the recipient may do</th>
                  <th>Whom Orrery sends it to</th>
                </tr>
              </thead>
              <tbody>
                {LEVELS.map(([l, may]) => (
                  <tr key={l}>
                    <td>
                      <span className={`tag tlp ${l.toLowerCase().replace('+', '-')}`}>TLP:{l}</span>
                    </td>
                    <td>{may}</td>
                    <td>{reachText(rel, kind, l) ?? '… (reading the relationships)'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="muted tl-n">
            TLP labels a whole record. Whom it reaches is what the relationships the deployment's operator keeps for this
            community say now (for a report or an advisory here). What a record discloses, fact by fact, and what stayed
            private is shown with the record.
          </div>
        </div>
      )}
    </span>
  )
}

/** What a recipient may do with a label (whom it reaches is shown next to it, from the relationships). */
export function tlpTitle(tlp?: string) {
  const l = LEVELS.find(([x]) => x === String(tlp || '').toUpperCase())
  return l ? `TLP:${l[0]} — ${l[1]}` : ''
}
