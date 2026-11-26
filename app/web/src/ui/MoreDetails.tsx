import { useStore } from '../store'
import { Basis } from './Basis'
import { pressable } from './pressable'
import { BasisRow, openRef, parseRef } from './Refs'
import { VerifiedTag } from './Trusted'
import { count } from '../count'

const pretty = (t: string) => {
  const n = t.replace(/^ext:/, '').replace(/[-_]+/g, ' ')
  return n.charAt(0).toUpperCase() + n.slice(1)
}

/** A dependency the catalog does not list (a vendor API, an RPC provider): what of yours uses it and how that is
 *  known, your chokepoint on it, and what the community holds about it. */
export function DependencyDetail({ id }: { id: string }) {
  const bundle = useStore((s) => s.bundle)
  const community = useStore((s) => s.community)
  const items = useStore((s) => s.items)
  const set = useStore((s) => s.set)
  const org = bundle?.org
  const cp = bundle?.triage?.chokepoints.find((c) => c.target === id)
  const uses = org?.dependencies.filter((d) => d.target === id) ?? []
  const comp = (cid: string) => org?.components.find((c) => c.id === cid)?.name ?? cid
  const members = community?.members.filter((m) => m.depends_on.includes(id)) ?? []
  const needs = community?.needs.filter((n) => n.target === id) ?? []
  const verifiers = community?.verifiers.filter((v) => v.modules.some((m) => m.target === id)) ?? []
  const findings = community?.findings.filter((f) => f.target === id) ?? []
  const threats = items.filter((i) => i.targets.includes(id))
  const empty = !uses.length && !cp && !members.length && !needs.length && !verifiers.length && !findings.length && !threats.length
  return (
    <>
      <div className="kicker">Dependency · off-chain · outside the catalog</div>
      <h2>{cp?.title.split(' — ')[0] ?? pretty(id)}</h2>
      <div className="muted" style={{ fontSize: 11.5 }}>
        Named in your files. The catalog has no entry for it, so no live flows or labelled addresses are shown.
      </div>
      {cp && (
        <div className="section">
          <div className="h">Your chokepoint on it</div>
          <div className="ev" {...pressable(() => set({ selection: { kind: 'chokepoint', id: cp.id } }))}>
            <div className="ref">
              <span>{cp.title}</span>
              <span className="o">{count(cp.uncertainty.length, 'unknown')}</span>
            </div>
          </div>
        </div>
      )}
      {uses.length > 0 && (
        <div className="section">
          <div className="h">What of yours depends on it, and how we know</div>
          {uses.map((d) => (
            <div key={d.component} className="ev" {...pressable(() => set({ selection: { kind: 'component', id: d.component } }))}>
              <div className="ref" style={{ alignItems: 'center' }}>
                <span>
                  {comp(d.component)} · {d.relation}
                </span>
                <Basis s={d.support ?? 'inferred'} title={d.support_note} />
              </div>
              <BasisRow list={d.evidence.map((e) => ({ ref: e.ref, kind: e.kind === 'file' ? 'file' : e.kind }))} label="Seen in" facts={false} />
            </div>
          ))}
        </div>
      )}
      {(needs.length > 0 || findings.length > 0 || verifiers.length > 0) && (
        <div className="section">
          <div className="h">In the community</div>
          {needs.map((n) => (
            <div key={n.id} style={{ fontSize: 12, marginBottom: 4 }}>
              need: <a className="ref-link" {...pressable(() => openRef(parseRef(`NEED:${n.id}`)))}>{n.title}</a>{' '}
              <span className="muted">· {n.requesters.length} organization(s) · {n.status}</span>
            </div>
          ))}
          {findings.map((f) => (
            <div key={f.id} style={{ fontSize: 12, marginBottom: 4, color: 'var(--community)' }}>
              result: <a className="ref-link" {...pressable(() => openRef(parseRef(f.id, 'record')))}>{f.title}</a>{' '}
              {f.withdrawal ? <span className="tag">{f.withdrawal.superseded_by ? 'superseded' : 'withdrawn'}</span> : <VerifiedTag v={f.verification} />} <span className="muted">· {f.verifier_name} · {f.result} · TLP:{f.tlp}</span>
            </div>
          ))}
          {verifiers.length > 0 && (
            <div className="muted" style={{ fontSize: 11.5 }}>Can verify it: {verifiers.map((v) => v.name).join(', ')}</div>
          )}
        </div>
      )}
      {members.length > 0 && (
        <div className="section">
          <div className="h">Community members depending on it</div>
          <div className="risk-sub">
            {members.map((m) => (
              <span key={m.id} className="tag" style={{ color: 'var(--community)' }} {...pressable(() => set({ selection: { kind: 'member', id: m.id } }))}>
                {m.name} {m.sample && <span className="sample-badge">sample</span>}
              </span>
            ))}
          </div>
        </div>
      )}
      {threats.length > 0 && (
        <div className="section">
          <div className="h">Known incidents & intel</div>
          {threats.slice(0, 6).map((t) => (
            <div key={t.id} className="ev" {...pressable(() => set({ selection: { kind: 'item', id: t.id } }))}>
              <div className="ref">
                <span style={{ color: '#ffb3c6' }}>{t.title}</span>
                <span className="o">{t.date ?? ''}</span>
              </div>
            </div>
          ))}
        </div>
      )}
      {empty && <div className="empty">Nothing else is known about it yet.</div>}
    </>
  )
}

/** The verifier hub on the globe: what this organization operates, maintains or can verify for others, each
 *  opening what it corresponds to, and how many members depend on it. */
export function ProviderDetail() {
  const view = useStore((s) => s.verifierView)
  const clusters = useStore((s) => s.clusters)
  const set = useStore((s) => s.set)
  if (!view) return null
  const usage = new Map(view.usage.map((u) => [u.module.target, u]))
  const name = (t: string) => usage.get(t)?.targetName ?? clusters.find((c) => c.id === t)?.name ?? pretty(t)
  return (
    <>
      <div className="kicker" style={{ color: '#7cf7ff' }}>
        As a provider · from its profile
      </div>
      <h2>{view.verifier.name}</h2>
      <div className="section">
        <div className="h">What it operates, maintains or can verify</div>
        {view.verifier.modules.map((m) => {
          const u = usage.get(m.target)
          return (
            <div key={`${m.target}-${m.name}`} className="ev" {...pressable(() => set({ selection: { kind: 'cluster', id: m.target } }))}>
              <div className="ref">
                <span>
                  {m.name} · {name(m.target)}
                </span>
                <span className="o">{u ? `${u.dependents.length} depend on it` : 'not on the map'}</span>
              </div>
            </div>
          )
        })}
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <button className="btn sm" onClick={() => set({ selection: null, collapsed: { ...useStore.getState().collapsed, panel: false } })}>
          Open the needs to verify
        </button>
      </div>
    </>
  )
}

type Mapping = { format: string | null; row: string | null; how: string; fit: string; fields: { field: string; as: string }[]; facts: { what: string; value: string }[]; why?: string }

/** How an uploaded item maps onto a standard: the format, how that was established, which part went where, and
 *  what it states that no standard carries (kept as facts); with every typed indicator it names. */
export function StandardMapping({ stats }: { stats?: Record<string, any> }) {
  const m = stats?.standard as Mapping | undefined
  const ind = (stats?.indicators ?? []) as { type: string; value: string; note?: string }[]
  if (!m && !ind.length) return null
  return (
    <div className="section std-mapping">
      {m && (
        <>
          <div className="h">Standard format</div>
          <div className="row" style={{ gap: 6, flexWrap: 'wrap', fontSize: 12 }}>
            <span className={`tag fit-${m.fit}`}>{m.fit}</span>
            <b>{m.format ?? 'no standard fits'}</b>
            <span className="muted">· {m.how}</span>
          </div>
          {m.why && <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>{m.why}</div>}
          {m.fields.length > 0 && (
            <div className="scroll-x">
              <table className="metrics" style={{ marginTop: 6 }}>
                <tbody>
                  {m.fields.map((f, i) => (
                    <tr key={i}>
                      <td>{f.field}</td>
                      <td className="mono muted">{f.as}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {m.facts.length > 0 && (
            <>
              <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>Kept as facts (no field of {m.format ?? 'a standard'} carries them)</div>
              <ul className="unknowns">
                {m.facts.map((f, i) => (
                  <li key={i}>
                    {f.what}
                    {f.value ? `: ${f.value}` : ''}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
      {ind.length > 0 && (
        <>
          <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>Indicators, by type</div>
          <div className="sc-ind">
            {ind.map((i, j) => (
              <code key={j} title={i.note}>
                {i.type}: {i.value}
              </code>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
