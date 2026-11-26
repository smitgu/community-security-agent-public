import { useStore } from '../store'
import { isMockReply, MockReply } from './MockReply'
import type { Control } from './Incidents'
import { BasisRow, Linked } from './Refs'
import { pressable } from './pressable'
import { utc } from '../decided'

const FIELDS: [keyof NonNullable<Control['basis']>, string][] = [
  ['who', 'Who can run it'],
  ['approval', 'Approval'],
  ['time_to_effect', 'Takes effect'],
  ['reversible', 'Reversible'],
  ['undo', 'Undo'],
  ['breaks', 'What stops working'],
]

/** One thing the organization can do in an incident: each part with the lines it comes from. */
function CapabilityCard({ c }: { c: Control }) {
  const basis = c.basis ?? {}
  const sourced = Object.values(basis).some((v) => v?.length)
  return (
    <div className="cap-card">
      <div className="cap-h">
        <b>{c.name}</b>
        {c.kind && <span className="tag">{c.kind}</span>}
        {c.reversible === false && <span className="tag bad">irreversible</span>}
        {(c.components ?? []).map((x) => {
          // a component on record opens its card (the capability window closes for it)
          const comp = useStore.getState().bundle?.org?.components.find((k) => k.id === x)
          return (
            <span key={x} className="tag comp"
              {...pressable(comp && (() => useStore.getState().set({ controlOpen: null, selection: { kind: 'component', id: x } })))}>
              {comp?.name ?? x}
            </span>
          )
        })}
      </div>
      <div className="cap-fields">
        {FIELDS.map(([k, label]) => {
          const v = c[k]
          if (v === undefined || v === null || v === '') return null
          const src = basis[k] ?? []
          return (
            <div key={k} className="cap-f">
              <div className="cap-k">{label}</div>
              <div className="cap-v">
                {typeof v === 'boolean' ? (v ? 'yes' : 'no') : <Linked text={String(v)} />}
                {src.length ? <BasisRow list={src} label="" facts={false} /> : sourced ? <span className="cap-nosrc">no file states this</span> : null}
              </div>
            </div>
          )
        })}
      </div>
      {!!c.steps?.length && (
        <ol className="ip-steps">
          {c.steps.map((s, j) => (
            <li key={j}>
              <span className="muted">{s.where}</span>
              {s.as ? <span className="muted"> · as {s.as}</span> : null}
              <div className="mono">
                <Linked text={s.do} />
              </div>
              {s.check && (
                <div className="muted">
                  check: <Linked text={s.check} />
                </div>
              )}
              <BasisRow list={s.basis} label="" facts={false} />
            </li>
          ))}
        </ol>
      )}
      {!!c.missing?.length && <div className="ip-missing">Missing before it can run: {c.missing.join(' · ')}</div>}
      {!sourced && <BasisRow list={c.evidence_checked?.length ? c.evidence_checked : c.evidence} label="Read from" facts={false} />}
    </div>
  )
}

// none read yet: one list, so the store's answer stays the same between reads (a new one each time loops React)
const NO_CONTROLS: Control[] = []

/** Everything the organization can do in an incident, read from its own files (private to it). */
export function CapabilitiesTab() {
  const controls = useStore((s) => s.incidents?.controls?.controls ?? NO_CONTROLS)
  const at = useStore((s) => s.incidents?.controls?.at)
  const model = useStore((s) => s.incidents?.controls?.llm)
  if (!controls.length && isMockReply(model)) return <MockReply model={model} />
  if (!controls.length)
    return <div className="empty">No response capabilities on record yet: the agent reads them from your runbook, contracts and access policies after the analysis.</div>
  // under the mock tag nothing was read from the files: the example is said as one, with no date and no count
  const mock = isMockReply(model)
  const gaps = mock ? 0 : controls.reduce((n, c) => n + (c.missing?.length ? 1 : 0), 0)
  return (
    <div className="cap-list">
      <MockReply model={model} />
      {mock ? (
        <p className="muted" style={{ fontSize: 11.5, lineHeight: 1.5 }}>
          An example of the form a response control takes. Nothing was read from your files.
        </p>
      ) : (
        <p className="muted" style={{ fontSize: 11.5, lineHeight: 1.5 }}>
          What your organization can do in an incident, read by your agent from your own files{at ? ` (${utc(at)})` : ''}.
          Each part shows the lines it comes from; <b>✓</b> means the quoted words are on those lines. {gaps ? `${gaps} still miss details before they can run.` : ''}{' '}
          They stay private to your organization; response plans run them.
        </p>
      )}
      {controls.map((c) => (
        <CapabilityCard key={c.id} c={c} />
      ))}
    </div>
  )
}

/** A capability opened from a plan, the first-line card or a source chip. */
export function ControlModal() {
  const id = useStore((s) => s.controlOpen)
  const model = useStore((s) => s.incidents?.controls?.llm)
  const c = useStore((s) => (s.incidents?.controls?.controls ?? []).find((x) => x.id === s.controlOpen))
  const set = useStore((s) => s.set)
  if (!id) return null
  return (
    <div className="scrim" onClick={() => set({ controlOpen: null })}>
      <div className="glass strong cap-modal" onClick={(e) => e.stopPropagation()}>
        <div className="hd">
          <span className="muted">Response capability · {id}</span>
          <button className="btn sm ghost" onClick={() => set({ controlOpen: null })}>
            ✕
          </button>
        </div>
        {c && <MockReply model={model} />}
        {c ? <CapabilityCard c={c} /> : <div className="empty">This capability is no longer on record.</div>}
      </div>
    </div>
  )
}
