import { useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { Field, Levels, Problem, Reading } from './common'
import { isoOrNone, useAdmin, when } from './read'
import { byText } from '../../decided'
import type { By } from '../../types'

type Link = { from: string; to: string; granted_by?: By; at?: string }
export type Rel = {
  id: string
  name: string
  from_role: string
  to_role: string
  created_by: string
  derived: string | null
  tlp: string[]
  direction: string
  about?: string[]
  valid_from?: string
  valid_until?: string
  release_at?: string
  acknowledge: boolean
  note?: string
  links?: Link[]
  grants?: string[]
}
type RelData = {
  records: Rel[]
  derived: Record<string, string>
  derivedEditable: string[]
  creators: string[]
  grants: Record<string, string>
  directions: string[]
  levels: string[]
  members: { id: string; name: string }[]
}
type Use = { at: string; event: string; record: string; title?: string; member: string; via?: string[]; by?: { name?: string } }

const WAY: Record<string, string> = { forward: 'from → to', backward: 'to → from', both: 'both ways' }

/** The relationships shared records flow along: the five Orrery derives from its data (narrowed here, never removed or
 *  made to connect others), and those with listed parties an administrator or the parties create. The guarantees are
 *  the server's: a record that would break one is refused, with why. */
export function RelationshipsAdmin() {
  const { data, error, reload } = useAdmin<RelData>('/admin/relationships')
  const push = useStore((s) => s.pushToast)
  const [editing, setEditing] = useState<Rel | 'new' | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  if (error) return <Problem text={`The relationships could not be read: ${error}`} />
  if (!data) return <Reading what="the relationships" />
  const name = (id: string) => data.members.find((m) => m.id === id)?.name ?? id
  const remove = async (r: Rel) => {
    setProblem(null)
    try {
      await api.del(`/admin/relationships/${encodeURIComponent(r.id)}`)
      push(`${r.name} removed. Sharing was updated.`, 'good')
      setRemoving(null)
      reload()
    } catch (e: any) {
      setProblem(e.message)
    }
  }
  return (
    <>
      <p className="admin-note">
        Who receives each shared record: as shipped, every member for CLEAR and GREEN, and for AMBER and above the organizations
        a record concerns. Narrow those (fewer TLP levels, a validity, receipts) or add relationships with listed parties: a
        supervisor, an audit engagement, an embargo that releases an AMBER+STRICT record to every member as GREEN at its date.
        Saving or removing a relationship changes who can read shared records.
      </p>
      <div className="admin-actions">
        <button className="btn sm primary" onClick={() => setEditing('new')} disabled={editing !== null}>
          Add a relationship
        </button>
      </div>
      <Problem text={problem} />
      {editing && (
        <RelForm key={editing === 'new' ? 'new' : editing.id} initial={editing === 'new' ? null : editing} data={data}
          onDone={(saved) => {
            setEditing(null)
            if (saved) {
              push(`${saved.name} saved. Sharing was updated.`, 'good')
              reload()
            }
          }} />
      )}
      <div className="admin-list">
        {data.records.map((r) => (
          <div key={r.id} className="admin-card">
            <div className="ac-h">
              <b>{r.name}</b> <span className="muted mono">{r.id}</span>
              <Levels tlp={r.tlp} />
              {r.derived ? <span className="tag">derived</span> : <span className="tag">links by {r.created_by === 'parties' ? 'the parties' : 'an administrator'}</span>}
              {r.acknowledge && <span className="tag">receipts asked</span>}
              {(r.grants ?? []).map((g) => (
                <span key={g} className="tag" title={data.grants[g]}>grants {g}</span>
              ))}
            </div>
            <div className="ac-b">
              <div>
                {r.from_role} → {r.to_role} · {WAY[r.direction] ?? r.direction}
                {r.about?.length ? ` · about ${r.about.join(', ')}` : ''}
              </div>
              {r.derived && <div>connects {data.derived[r.derived] ?? r.derived}</div>}
              {(r.valid_from || r.valid_until || r.release_at) && (
                <div>
                  {r.valid_from ? `from ${when(r.valid_from)} ` : ''}
                  {r.valid_until ? `until ${when(r.valid_until)} ` : ''}
                  {r.release_at ? `· released to every member as GREEN at ${when(r.release_at)}` : ''}
                </div>
              )}
              {!r.derived && (
                <div>
                  {(r.links ?? []).length
                    ? (r.links ?? []).map((l) => `${name(l.from)} → ${name(l.to)}${l.granted_by ? ` (granted by ${byText(l.granted_by)}, ${when(l.at)})` : ''}`).join('; ')
                    : 'no links yet'}
                </div>
              )}
              {r.note && <div className="muted">{r.note}</div>}
            </div>
            <div className="ac-act">
              <button className="btn sm" onClick={() => setEditing(r)} disabled={editing !== null}>
                {r.derived ? 'Narrow' : 'Edit'}
              </button>
              {!r.derived &&
                (removing === r.id ? (
                  <>
                    <button className="btn sm" onClick={() => remove(r)}>Confirm: remove {r.name}</button>
                    <button className="btn sm ghost" onClick={() => setRemoving(null)}>Keep it</button>
                  </>
                ) : (
                  <button className="btn sm ghost" onClick={() => setRemoving(r.id)}>Remove</button>
                ))}
            </div>
          </div>
        ))}
      </div>
      <RecentUses name={name} />
    </>
  )
}

function RelForm({ initial, data, onDone }: { initial: Rel | null; data: RelData; onDone: (saved: Rel | null) => void }) {
  const derived = !!initial?.derived
  const fixed = (k: string) => derived && !data.derivedEditable.includes(k)
  const [f, setF] = useState({
    id: initial?.id ?? '',
    name: initial?.name ?? '',
    from_role: initial?.from_role ?? '',
    to_role: initial?.to_role ?? '',
    created_by: initial?.created_by ?? 'administrator',
    tlp: initial?.tlp ?? ['AMBER+STRICT', 'RED'],
    direction: initial?.direction ?? 'forward',
    about: (initial?.about ?? []).join(', '),
    valid_from: initial?.valid_from ?? '',
    valid_until: initial?.valid_until ?? '',
    release_at: initial?.release_at ?? '',
    acknowledge: initial?.acknowledge ?? false,
    grants: initial?.grants ?? [],
    note: initial?.note ?? '',
    links: (initial?.links ?? []).map((l) => ({ from: l.from, to: l.to })),
  })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const upd = (p: Partial<typeof f>) => setF({ ...f, ...p })
  const save = async () => {
    setBusy(true)
    setProblem(null)
    const common = { name: f.name, from_role: f.from_role, to_role: f.to_role, tlp: f.tlp, valid_from: isoOrNone(f.valid_from),
      valid_until: isoOrNone(f.valid_until), acknowledge: f.acknowledge, note: f.note }
    const body = derived ? common : {
      ...common, id: f.id, created_by: f.created_by, direction: f.direction, release_at: isoOrNone(f.release_at), grants: f.grants,
      about: f.about.split(',').map((x) => x.trim()).filter(Boolean), links: f.links.filter((l) => l.from && l.to) }
    try {
      const saved = initial ? await api.put<Rel>(`/admin/relationships/${encodeURIComponent(initial.id)}`, body)
        : await api.post<Rel>('/admin/relationships', body)
      onDone(saved)
    } catch (e: any) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="admin-form" role="form" aria-label={initial ? `Edit ${initial.name}` : 'Add a relationship'}>
      <div className="wide">
        <b>{initial ? (derived ? `Narrow ${initial.name}` : `Edit ${initial.name}`) : 'Add a relationship'}</b>
        {derived && <span className="muted"> · Orrery derives whom it connects; its levels, validity and receipts are yours to narrow</span>}
      </div>
      <Field label="Id">
        <input type="text" value={f.id} disabled={!!initial} onChange={(e) => upd({ id: e.target.value })} placeholder="supervisor-of" />
      </Field>
      <Field label="Name"><input type="text" value={f.name} onChange={(e) => upd({ name: e.target.value })} placeholder="Supervisor of" /></Field>
      <Field label="From role"><input type="text" value={f.from_role} onChange={(e) => upd({ from_role: e.target.value })} placeholder="institution" /></Field>
      <Field label="To role"><input type="text" value={f.to_role} onChange={(e) => upd({ to_role: e.target.value })} placeholder="supervisor" /></Field>
      <Field label="Who creates its links">
        <select value={f.created_by} disabled={fixed('created_by')} onChange={(e) => upd({ created_by: e.target.value })}>
          {(derived ? data.creators : data.creators.filter((c) => c !== 'analysis')).map((c) => (
            <option key={c} value={c}>{c === 'parties' ? 'the parties (an administrator of the sending organization)' : c === 'administrator' ? 'an administrator (you)' : 'the analysis'}</option>
          ))}
        </select>
      </Field>
      <Field label="Direction" hint="forward only when the parties create its links, for an embargo and for a grant">
        <select value={f.direction} disabled={fixed('direction')} onChange={(e) => upd({ direction: e.target.value })}>
          {data.directions.map((d) => <option key={d} value={d}>{WAY[d] ?? d}</option>)}
        </select>
      </Field>
      <Field label="TLP levels that flow along it">
        <span className="admin-checks">
          {data.levels.map((l) => (
            <label key={l}>
              <input type="checkbox" checked={f.tlp.includes(l)}
                onChange={(e) => upd({ tlp: e.target.checked ? [...f.tlp, l] : f.tlp.filter((x) => x !== l) })} /> {l}
            </label>
          ))}
        </span>
      </Field>
      <Field label="About (targets, comma-separated; empty: all)">
        <input type="text" value={f.about} disabled={fixed('about')} onChange={(e) => upd({ about: e.target.value })} placeholder="across, lido" />
      </Field>
      <Field label="Valid from" hint="ISO time with its zone"><input type="text" value={f.valid_from} onChange={(e) => upd({ valid_from: e.target.value })} placeholder="2026-11-01T09:00:00Z" /></Field>
      <Field label="Valid until"><input type="text" value={f.valid_until} onChange={(e) => upd({ valid_until: e.target.value })} placeholder="2027-11-01T09:00:00Z" /></Field>
      <Field label="Embargo released at" hint="AMBER+STRICT only, about named targets; releases only the advisory its from-party publishes under it, as GREEN">
        <input type="text" value={f.release_at} disabled={fixed('release_at')} onChange={(e) => upd({ release_at: e.target.value })} />
      </Field>
      <Field label="Receipts">
        <label className="admin-checks">
          <input type="checkbox" checked={f.acknowledge} onChange={(e) => upd({ acknowledge: e.target.checked })} /> each recipient acknowledges receipt
        </label>
      </Field>
      {!derived && (
        <Field label="What its to-party may read of its from-party" hint="evidence needs a validity end; forward only; no embargo">
          <span className="admin-checks">
            {Object.entries(data.grants).map(([g, what]) => (
              <label key={g} title={what}>
                <input type="checkbox" checked={f.grants.includes(g)}
                  onChange={(e) => upd({ grants: e.target.checked ? [...f.grants, g] : f.grants.filter((x) => x !== g) })} /> {g}
              </label>
            ))}
          </span>
        </Field>
      )}
      <div className="wide">
        <Field label="Note"><input type="text" value={f.note} onChange={(e) => upd({ note: e.target.value })} placeholder="what it is for" /></Field>
      </div>
      {!derived && (
        <div className="wide">
          <span className="af-l muted">Links (from → to)</span>
          {f.links.map((l, i) => (
            <div key={i} className="row" style={{ marginTop: 4 }}>
              {(['from', 'to'] as const).map((side) => (
                <select key={side} aria-label={`Link ${i + 1} ${side}`} value={l[side]}
                  onChange={(e) => upd({ links: f.links.map((x, j) => (j === i ? { ...x, [side]: e.target.value } : x)) })}>
                  <option value="">{side}…</option>
                  {data.members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              ))}
              <button className="btn sm ghost" onClick={() => upd({ links: f.links.filter((_, j) => j !== i) })}>withdraw</button>
            </div>
          ))}
          <button className="btn sm" style={{ marginTop: 6 }} onClick={() => upd({ links: [...f.links, { from: '', to: '' }] })}>+ link</button>
        </div>
      )}
      <div className="wide">
        <Problem text={problem} />
        <div className="row">
          <button className="btn sm primary" disabled={busy} onClick={save}>{busy ? <span className="spin" /> : null} Save</button>
          <button className="btn sm ghost" disabled={busy} onClick={() => onDone(null)}>Cancel</button>
        </div>
      </div>
    </div>
  )
}

/** The latest uses of the relationships: a record reaching a member along them, no longer reaching it, a receipt
 *  acknowledged. */
function RecentUses({ name }: { name: (id: string) => string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="admin-sub">
      <button className="linkish" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? '▾' : '▸'} Latest uses of the relationships
      </button>
      {open && <Uses name={name} />}
    </div>
  )
}

function Uses({ name }: { name: (id: string) => string }) {
  const { data, error } = useAdmin<{ uses: Use[] }>('/admin/relationships/uses?limit=50')
  if (error) return <Problem text={`The uses could not be read: ${error}`} />
  if (!data) return <Reading what="the uses" />
  if (!data.uses.length) return <div className="muted admin-note">No record has reached a member along them yet.</div>
  const member = (p: string) => name(p.replace(/^organization:/, ''))
  return (
    <ol className="admin-history">
      {data.uses.map((u, i) => (
        <li key={`${u.at}-${i}`}>
          <span className="mono muted">{when(u.at)}</span>
          <span>
            {u.event === 'acknowledged'
              ? `${member(u.member)} acknowledged receipt of ${u.record}${u.by?.name ? ` (${u.by.name})` : ''}`
              : `${u.title ?? u.record} ${u.event === 'shared' ? 'reached' : 'no longer reaches'} ${member(u.member)}${u.via?.length ? ` along ${u.via.join(', ')}` : ''}`}
          </span>
        </li>
      ))}
    </ol>
  )
}
