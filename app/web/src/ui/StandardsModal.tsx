import { Fragment, useEffect, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { loadFailed } from '../loads'
import { merge, useClientYours, YoursRow, type Link } from './StandardsLinks'
import { pressable } from './pressable'
import { CandidateNote, type Note } from './roles/CandidateNote'
import { CloseButton } from './Collapse'

interface Row {
  id: string
  standard: string
  says: string
  used: string
  cannot: string
  fit: 'inside' | 'partial' | 'outside'
  // the rows that carry what this one cannot say, and the part that is Orrery's own method
  next?: string[]
  own?: string
}
interface View {
  map: Row[]
  counts: Record<string, number>
  documents: string[]
  // per row, the documents and reports ingested in its format
  ingested?: Record<string, Link[]>
}

function download(name: string, obj: unknown) {
  saveText(name, JSON.stringify(obj, null, 2), 'application/json')
}

function saveText(name: string, text: string, type: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type }))
  a.download = name
  a.click()
}

const isCandidate = (r: Row) => r.standard.startsWith('(candidate)')
const shortName = (r: Row) => r.standard.replace(/^\(candidate\)\s*/, '')
const NOTES = 'the notes on the candidate standards'

/** The standards Orrery reads and writes, how far each carries what Orrery records, and the candidate standards. */
export function StandardsModal({ onClose }: { onClose: () => void }) {
  const oid = useStore((s) => s.bundle?.meta.id)
  const push = useStore((s) => s.pushToast)
  const [view, setView] = useState<View | null>(null)
  const [busy, setBusy] = useState(false)
  const [server, setServer] = useState<Record<string, Link[]>>({})
  const [notes, setNotes] = useState<Note[]>([])
  const client = useClientYours()
  const loadNotes = () =>
    oid ? api.get<{ notes: Note[] }>(`/orgs/${oid}/standards/notes`).then((r) => setNotes(r.notes)).catch(loadFailed(NOTES)) : undefined
  const load = () => api.get<View>('/standards').then(setView).catch(loadFailed('the standards'))
  useEffect(() => {
    load()
  }, [])
  useEffect(() => {
    setServer({})
    if (oid)
      api
        .get<{ yours: Record<string, Link[]> }>(`/orgs/${oid}/standards`)
        .then((r) => setServer(r.yours))
        .catch(loadFailed('what your records carry of each standard'))
    if (oid)
      api
        .get<{ notes: Note[] }>(`/orgs/${oid}/standards/notes`)
        .then((r) => setNotes(r.notes))
        .catch(loadFailed(NOTES))
  }, [oid])
  const upload = async (f: File | undefined) => {
    if (!f) return
    setBusy(true)
    try {
      const r = await api.uploadOne<any>('/intel/documents', f, {})
      push(`Read as ${r.format}: ${r.items.length} item(s) ingested · ${r.reassessed.length} organization(s) re-evaluated`, 'good')
      load()
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(false)
    }
  }
  const exportMap = async (format: 'md' | 'json') => {
    try {
      const r = await fetch(`/api/standards/export?format=${format}`)
      if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
      saveText(`orrery-standards.${format}`, await r.text(), format === 'md' ? 'text/markdown' : 'application/json')
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const rows = view?.map ?? []
  const byId = new Map(rows.map((r) => [r.id, r]))
  const jump = (id: string) => document.getElementById(`std-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  const firstCandidate = rows.find(isCandidate)?.id
  return (
    <div className="scrim" onClick={onClose}>
      <div className="glass strong modal" style={{ width: 'min(1080px, calc(100vw - 32px))' }} onClick={(e) => e.stopPropagation()}>
        <CloseButton onClose={onClose} label="Close the standards" />
        <div className="kicker">Standards</div>
        <h2>What each standard carries, and where it stops</h2>
        <p className="sub">
          Each standard below is read or written by Orrery and used as it is. Its fit says how much of what Orrery records for
          that purpose it carries: <i>inside</i> (all of it), <i>partial</i> (the rest is carried by the rows it names), or
          <i> outside</i> (no standard carries it yet: the candidate standards at the end). Above the standards sits the
          method: it decides which records apply to <i>you</i>, ranks them within your checking budget, shows where no basis
          exists, and turns those gaps into questions that someone who can know is able to answer.
        </p>
        <div className="scroll-x">
          <table className="metrics std-map">
            <thead>
              <tr>
                <th>Standard</th>
                <th>Fit</th>
                <th>What it says</th>
                <th>How Orrery uses it</th>
                <th>What it cannot say — the level Orrery adds</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const links = merge(merge(server[r.id], client[r.id]), view?.ingested?.[r.id])
                return (
                  <Fragment key={r.id}>
                    {r.id === firstCandidate && (
                      <tr className="std-band">
                        <td colSpan={5}>
                          Candidate standards — what Orrery records today that no standard carries yet, each at the size of a
                          standard of its own. For these, the last column says where the nearest existing standards stop.
                        </td>
                      </tr>
                    )}
                    <tr id={`std-${r.id}`} className={isCandidate(r) ? 'candidate' : ''}>
                      <td style={{ fontWeight: 600, whiteSpace: isCandidate(r) ? 'normal' : 'nowrap', minWidth: 150 }}>
                        {isCandidate(r) && <span className="std-cand">candidate</span>}
                        {shortName(r)}
                      </td>
                      <td>
                        <span className={`tag fit-${r.fit ?? 'inside'}`}>{r.fit ?? 'inside'}</span>
                      </td>
                      <td>{r.says}</td>
                      <td style={{ color: '#bfe6ff' }}>{r.used}</td>
                      <td style={{ color: '#ffd9a0' }}>
                        {r.cannot}
                        {(r.next?.length || r.own) && (
                          <div className="std-next">
                            {r.next?.length ? (
                              <>
                                → carried by{' '}
                                {r.next.map((n, i) => (
                                  <Fragment key={n}>
                                    {i ? ', ' : ''}
                                    <a className="ref-link" {...pressable(() => jump(n))}>
                                      {byId.get(n) ? shortName(byId.get(n)!) : n}
                                    </a>
                                  </Fragment>
                                ))}
                              </>
                            ) : null}
                            {r.own ? <div>Orrery’s own method: {r.own}</div> : null}
                          </div>
                        )}
                      </td>
                    </tr>
                    {links.length > 0 && (
                      <tr className="std-yours-row">
                        <td colSpan={5}>
                          <YoursRow links={links} onOpen={onClose} label={view?.ingested?.[r.id]?.length ? 'Yours · ingested' : 'Yours'} />
                        </td>
                      </tr>
                    )}
                    {oid && isCandidate(r) && (
                      <tr className="std-yours-row">
                        <td colSpan={5}>
                          <CandidateNote oid={oid} row={r.id} notes={notes} onChange={loadNotes} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="std-counts">
          {view &&
            Object.entries(view.counts).map(([k, v]) => (
              <div key={k} className="sumbox">
                <div className="v">{v.toLocaleString()}</div>
                <div className="k">{k}</div>
              </div>
            ))}
        </div>
        <div className="section">
          <div className="h">In and out, in standard form</div>
          <div className="actions">
            <label className="btn sm">
              {busy ? <span className="spin" /> : null} Ingest a standard document (CSAF, CycloneDX, OpenVEX, STIX 2.1, OSV, CACAO)
              <input type="file" accept=".json" hidden onChange={(e) => upload(e.target.files?.[0])} />
            </label>
            <button className="btn sm" disabled={!oid} onClick={async () => oid && download('vex.csaf.json', await api.get(`/orgs/${oid}/export/vex`))}>
              Download your CSAF VEX
            </button>
            <button className="btn sm" onClick={async () => download('community.stix.json', await api.get('/community/export/stix'))}>
              Download information needs & results (STIX 2.1)
            </button>
          </div>
          <div className="note">
            Where a standard has no field for what the method produces — a question that needs an answer, a loss bound, who can
            verify — the export uses that standard’s extension mechanism (x_orrery_* properties, an in-toto predicate type) and
            says so. Each record's TLP determines its recipients. The demo exports unsigned statements.
          </div>
        </div>
        <div className="section">
          <div className="h">This list, for standards discussions</div>
          <div className="actions">
            <button className="btn sm" onClick={() => exportMap('md')} title="The table above, the candidate standards and what Orrery shares under each row">
              Download as Markdown
            </button>
            <button className="btn sm" onClick={() => exportMap('json')} title="The same rows as data">
              Download as JSON
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
