import { useMemo } from 'react'
import { fmtUsd } from '../api'
import { useStore } from '../store'
import type { Chokepoint, NeedDraft } from '../types'
import { Bar } from './TriagePanel'
import { Basis } from './Basis'
import { Ladder } from './Ladder'
import { pressable } from './pressable'
import { RefChip, openRef, parseRef } from './Refs'
import { openShare } from '../navigate'
import { TrustedList, VerifiedTag } from './Trusted'

const openRecord = (id: string) => openRef(parseRef(id, 'record'))

/** For one risk: what each side disclosed so it could be judged, and what each kept private. Each side
 *  works on its full information in its own view; only the parts below crossed to the others. */
function DisclosureLedger({ c, draft, mine }: { c: Chokepoint; draft: NeedDraft | null; mine: any }) {
  const community = useStore((s) => s.community)
  // the server sends only the results this organization may read (a restricted one only to its audience)
  const visible = (community?.findings ?? []).filter((f: any) => f.target === c.target)
  const sig = mine?.requesters?.find((d: any) => d.from === useStore.getState().bundle?.meta.id)
  return (
    <div className="section ledger">
      <div className="h">What was shared to judge this — and what stayed private</div>
      <div className="ledger-grid">
        <div className="lcol">
          <div className="lh">You</div>
          <div className="lsub">shared with the community</div>
          {mine ? (
            <ul>
              <li>the target: <b>{draft?.targetName ?? c.target}</b></li>
              <li>the question, without your details: “{mine.question}”</li>
              {sig?.exposure_band && <li>exposure band {sig.exposure_band}</li>}
              <li>{sig?.anonymous ? 'anonymously' : 'under your name'} · TLP:{sig?.tlp ?? 'GREEN'}</li>
            </ul>
          ) : (
            <div className="muted">nothing yet — prepare the need in Share</div>
          )}
          <div className="lsub">kept in your workspace</div>
          <ul className="priv">
            {(draft?.withheld ?? ['component names', 'amounts', 'files']).filter(Boolean).map((w) => (
              <li key={w}>{w}</li>
            ))}
            <li>your files and full analysis (used only in your own view)</li>
          </ul>
        </div>
        <div className="lcol">
          <div className="lh">Verifiers</div>
          {!visible.length && (
            <div className="muted">
              no result shared with you yet
            </div>
          )}
          {visible.map((f: any) => (
            <div key={f.id} className="lfinding">
              <div>
                <a className="ref-link" {...pressable(() => openRecord(f.id))}>
                  <b>{f.verifier_name}</b>
                </a>{' '}
                {f.withdrawal ? <span className="tag">{f.withdrawal.superseded_by ? 'superseded' : 'withdrawn'}</span> : <VerifiedTag v={f.verification} />} <span className="muted">· {f.result} · TLP:{f.tlp}</span>
              </div>
              <div className="lsub">shared in the result</div>
              <ul>
                {(f.disclosure?.share ?? []).slice(0, 6).map((s: any, i: number) => (
                  <li key={i} title={s.answers}>{s.what}</li>
                ))}
                {!f.disclosure?.share?.length && f.summary && <li>{f.summary.slice(0, 220)}</li>}
                {f.bound?.value && (
                  <li>
                    loss bound <b>{f.bound.value}</b>
                    {f.bound.method ? <span className="muted"> — {f.bound.method.slice(0, 120)}</span> : null}
                  </li>
                )}
                {f.scope && <li className="muted">scope: {f.scope.slice(0, 200)}</li>}
              </ul>
              {f.disclosure && (
                <>
                  <div className="lsub">kept private by the verifier</div>
                  <ul className="priv">
                    <li>{f.disclosure.kept_private} item(s) of its own records, not needed for the question</li>
                    {!!f.disclosure.commitments?.length && (
                      <li>
                        {f.disclosure.commitments.length} cited file(s) committed by hash only:{' '}
                        <span className="mono">
                          {f.disclosure.commitments.map((x: any) => `${x.path.split('/').pop()} ${x.sha256.slice(0, 10)}…`).join(', ')}
                        </span>
                      </li>
                    )}
                  </ul>
                </>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

export function ChokeDetail({ c }: { c: Chokepoint }) {
  const bundle = useStore((s) => s.bundle)!
  const items = useStore((s) => s.items)
  const classes = useStore((s) => s.classes)
  const community = useStore((s) => s.community)
  // what Share prepared for this gap, once it did (it is prepared there, not here)
  const draft = useStore((s) => s.needDrafts[c.id] ?? null)
  const all = useMemo(() => new Map([...items, ...classes].map((i) => [i.id, i])), [items, classes])
  const mine = community?.needs.find((n) => n.target === c.target && n.requesters.some((d) => d.from === bundle.meta.id))
  const others = community?.needs.filter((n) => n.target === c.target && !n.requesters.some((d) => d.from === bundle.meta.id)) ?? []
  const prepare = () => openShare({ kind: 'need', chokepoint: c.id }, { kind: 'chokepoint', id: c.id, title: c.title })
  return (
    <>
      <div className="kicker" style={{ color: 'var(--choke)' }}>
        <span className="ring" style={{ width: 16, height: 16, fontSize: 9, borderRadius: '50%', border: '1px solid var(--choke)', display: 'grid', placeItems: 'center' }}>
          ?
        </span>
        Chokepoint · impact {c.blast_radius.toFixed(2)} (agent estimate, used for ordering only)
      </div>
      <h2>{c.title}</h2>
      <div className="state-explain" style={{ ['--sc' as any]: '#ffd27a' }}>
        <div>
          <b>Unknown, not low.</b> {c.question}
        </div>
      </div>
      <div className="axes" style={{ marginTop: 12 }}>
        <div className="axis">
          <div className="k">
            <span>BLAST RADIUS</span>
            <span className="mono">{c.blast_radius.toFixed(2)}</span>
          </div>
          <Bar v={c.blast_radius} color="#ffd27a" />
        </div>
        <div className="axis">
          <div className="k">
            <span>WHAT YOU DON'T KNOW</span>
            <span className="mono">{c.uncertainty.length}</span>
          </div>
          <Bar v={c.uncertainty.length / 6} color="#b7a6ff" />
        </div>
      </div>
      <Ladder oid={bundle.meta.id} kind="chokepoint" id={c.id} />
      <div className="section">
        <div className="h">What can be lost through it</div>
        {c.loss_bound?.status === 'verified' ? (
          <div className="state-explain" style={{ ['--sc' as any]: '#5ef2d0' }}>
            <div>
              <b>{c.loss_bound.first_party ? 'Counted bound' : 'Verified bound'}:</b> {c.loss_bound.value} — shared by{' '}
              {c.loss_bound.item ? <a className="ref-link" {...pressable(() => openRecord(c.loss_bound!.item!))}>{c.loss_bound.by}</a> : c.loss_bound.by}
              {c.loss_bound.first_party ? " (its provider's own declaration)" : c.loss_bound.first_party === null
                ? ' (whether its provider operates or maintains it was not recorded: published before Orrery 0.3.0)' : ''}
            </div>
          </div>
        ) : (
          <div className="state-explain" style={{ ['--sc' as any]: '#ff4d7a' }}>
            <div>
              <b>No basis.</b> {(c.loss_bound?.note ?? 'no verified bound').replace(/^\w/, (m) => m.toUpperCase())}. The values below are what the dependents hold — upper
              bounds, not loss estimates.
            </div>
          </div>
        )}
      </div>
      {c.exposures && c.exposures.length > 0 && (
        <div className="section">
          <div className="h">Who depends on it, and how we know</div>
          {c.exposures.map((x, i) => (
            <div
              key={i}
              className="ev"
              style={{ opacity: x.support === 'unsupported' || x.support === 'inferred' ? 0.75 : 1 }}
              {...pressable(x.component && (() => useStore.getState().set({ selection: { kind: 'component', id: x.component } })))}
            >
              <div className="ref" style={{ alignItems: 'center' }}>
                <span>
                  {x.name} · {x.relation}
                </span>
                <Basis s={x.support} title={x.support_note} />
              </div>
              {x.evidence && (
                <div style={{ marginTop: 3 }}>
                  <RefChip b={{ ref: x.evidence, kind: 'file', quote: x.excerpt || undefined }} />
                </div>
              )}
              <div className="row" style={{ marginTop: 4, fontSize: 11, color: 'var(--text2)' }}>
                holds {x.value ? fmtUsd(x.value) : '—'} <Basis s={x.value_basis} title={x.value_ref ?? undefined} />
              </div>
              {x.support_note && <pre>{x.support_note}</pre>}
            </div>
          ))}
        </div>
      )}
      <div className="section">
        <div className="h">Missing information</div>
        <ul className="unknowns">
          {c.uncertainty.map((u, i) => (
            <li key={i}>{u}</li>
          ))}
        </ul>
      </div>
      <div className="section">
        <div className="h">Threat pressure</div>
        {c.pressure.slice(0, 6).map((p) => {
          const it = all.get(p)
          return (
            <div key={p} className="row pressure-row" style={{ fontSize: 11.5, color: 'var(--text2)', marginBottom: 3 }} {...pressable(() => openRecord(p))}>
              <span style={{ color: 'var(--threat)' }}>●</span> {it?.title ?? p}
              {it?.stats?.recentLoss ? <span className="muted mono">· {fmtUsd(it.stats.recentLoss)} recent</span> : it?.lossUsd ? <span className="muted mono">· {fmtUsd(it.lossUsd)}</span> : null}
            </div>
          )
        })}
      </div>
      <div className="section">
        <div className="h">Evidence that would settle it</div>
        <ul className="because" style={{ ['--pc' as any]: '#ffd27a' }}>
          {c.evidence_needed.map((u, i) => (
            <li key={i}>{u}</li>
          ))}
        </ul>
        <div className="muted" style={{ fontSize: 11.5 }}>Who can verify: {c.who_can_verify}</div>
      </div>
      {c.verified_by.length > 0 && (
        <div className="section">
          <div className="h">Community verification</div>
          {c.verified_by.map((v) => (
            <div key={v.id} style={{ fontSize: 12, color: v.verified ? 'var(--community)' : 'var(--text2)' }}>
              <a className="ref-link" {...pressable(() => openRecord(v.id))}>{v.by}</a>{' '}
              <VerifiedTag v={v.verified ? { status: 'verified', first_party: v.first_party }
                : { status: 'unverified', why: `${v.by} was not on the community's trusted verifier list for it when it published this`, first_party: v.first_party }} />
              : {v.result} {v.scope ? `— ${v.scope}` : ''}
            </div>
          ))}
        </div>
      )}
      <TrustedList target={c.target} />
      <DisclosureLedger c={c} draft={draft} mine={mine} />
      <div className="section">
        <div className="h">Ask the community what is missing</div>
        {mine ? (
          <div className="state-explain" style={{ ['--sc' as any]: '#5ef2d0' }}>
            <div>
              <b>Disclosed.</b> {mine.title} — now held by {mine.requesters.filter((d) => d.role === 'institution').length} institution(s),{' '}
              {mine.requesters.filter((d) => d.role === 'supervisor').length} supervisor(s) · {mine.status}
            </div>
          </div>
        ) : (
          <p className="muted" style={{ fontSize: 11.5, margin: '0 0 8px' }}>
            The information need for this gap is prepared in Share: what would be disclosed, to whom (its TLP), what stays in your
            workspace, then your approval. Opening it there discloses nothing.
          </p>
        )}
        <button className="btn sm primary" onClick={prepare}>
          {mine ? 'Open the need in Share →' : 'Prepare the information need in Share →'}
        </button>
        {others.length > 0 && (
          <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>
            Related needs on this target: {others.map((n) => `${n.title} (${n.requesters.length} organization${n.requesters.length === 1 ? '' : 's'})`).join('; ')}
          </div>
        )}
      </div>
    </>
  )
}
