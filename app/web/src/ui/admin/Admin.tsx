import { type AdminSection, useStore } from '../../store'
import { Organizations } from './Organizations'
import { RelationshipsAdmin } from './RelationshipsAdmin'
import { SourcesAdmin } from './SourcesAdmin'
import { VerifiersAdmin } from './VerifiersAdmin'
import { FundAdmin } from './FundAdmin'
import { RunsAdmin } from './RunsAdmin'
import { PlatformHistory } from './PlatformHistory'
import { Aggregates } from './Aggregates'
import './admin.css'

const SECTIONS: [AdminSection, string][] = [
  ['aggregates', 'Figures and standards input'],
  ['organizations', 'Organizations'],
  ['relationships', 'Relationships'],
  ['sources', 'Sources'],
  ['verifiers', 'Trusted verifiers'],
  ['fund', 'Verification fund'],
  ['runs', 'Head-to-head runs'],
  ['history', 'History'],
]

/** The administration screen of the deployment's operator: de-identified figures across the community and the
 *  standards input report, the organizations in the community and their roles, the relationships shared
 *  records flow along, the sources Orrery reads, the trusted verifier list, the verification fund's review of
 *  contributions and closing of quarters, the head-to-head runs (started only here, on the model shown, with an
 *  estimate) and the platform's history. The server lets only the
 *  operator reach it and records every change under the signed-in person; no agent reaches any of it. */
export function Admin() {
  const section = useStore((s) => s.adminSection)
  const set = useStore((s) => s.set)
  const auth = useStore((s) => s.auth)
  const label = SECTIONS.find(([k]) => k === section)?.[1] ?? ''
  return (
    <div className="admin fade-in">
      <header className="admin-head glass strong">
        <div className="ah-t">
          <h2>Administration</h2>
          <div className="muted">
            You operate this installation{auth?.operatorAs ? ` (${auth.operatorAs})` : ''}. Every change is checked first and
            recorded under your name in Administration → History, with what it was before. No agent reads or changes anything here.
          </div>
        </div>
        <div className="tabs" role="tablist" aria-label="Administration">
          {SECTIONS.map(([k, l]) => (
            <button key={k} role="tab" aria-selected={section === k} className={section === k ? 'on' : ''}
              onClick={() => set({ adminSection: k })}>
              {l}
            </button>
          ))}
        </div>
      </header>
      <section className="admin-body glass strong" role="tabpanel" aria-label={label}>
        {section === 'aggregates' && <Aggregates />}
        {section === 'organizations' && <Organizations />}
        {section === 'relationships' && <RelationshipsAdmin />}
        {section === 'sources' && <SourcesAdmin />}
        {section === 'verifiers' && <VerifiersAdmin />}
        {section === 'fund' && <FundAdmin />}
        {section === 'runs' && <RunsAdmin />}
        {section === 'history' && <PlatformHistory />}
      </section>
    </div>
  )
}
