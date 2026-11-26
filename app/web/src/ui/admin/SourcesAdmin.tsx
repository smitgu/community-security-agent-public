import { useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { Field, Problem, Reading } from './common'
import { every, useAdmin } from './read'

export type Source = {
  id: string
  name: string
  format: string
  enabled: boolean
  url?: string
  page?: string
  interval: number
  floor?: number
  plain_interval?: number
  conditional?: boolean | null
  why: string
  terms: string
  terms_url?: string
  concerns: 'all' | string[]
  tlp: string
  options?: Record<string, unknown>
  auth?: { env: string; header?: string; scheme?: string }
  headers?: Record<string, string>
  built_in?: boolean
}
type Format = { title: string; reads: string; kind: string; unique: boolean; options: string[] }
type SourceData = { records: Source[]; members: { id: string; name: string }[]; levels: string[]; formats: Record<string, Format> }

/** The sources Orrery reads: each with its format, schedule and why, terms of use, whom it concerns and the TLP of what
 *  it gives. A source Orrery ships is turned off, not removed; a new one in a format Orrery reads is configuration. */
export function SourcesAdmin() {
  const { data, error, reload } = useAdmin<SourceData>('/admin/sources')
  const push = useStore((s) => s.pushToast)
  const [editing, setEditing] = useState<Source | 'new' | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  if (error) return <Problem text={`The sources could not be read: ${error}`} />
  if (!data) return <Reading what="the sources" />
  const name = (id: string) => data.members.find((m) => m.id === id)?.name ?? id
  const change = async (s: Source, body: Partial<Source>, said: string) => {
    setBusy(s.id)
    setProblem(null)
    try {
      await api.put(`/admin/sources/${encodeURIComponent(s.id)}`, { ...s, ...body })
      push(said, 'good')
      reload()
    } catch (e: any) {
      setProblem(`${s.name}: ${e.message}`)
    } finally {
      setBusy(null)
    }
  }
  const remove = async (s: Source) => {
    setProblem(null)
    try {
      await api.del(`/admin/sources/${encodeURIComponent(s.id)}`)
      push(`${s.name} removed; its records are withdrawn from the members`, 'good')
      setRemoving(null)
      reload()
    } catch (e: any) {
      setProblem(`${s.name}: ${e.message}`)
    }
  }
  return (
    <>
      <p className="admin-note">
        What Orrery reads for every member. A source turned off gives its records no more, and they are withdrawn from the
        members at the next publication; one that concerns some members only reaches them alone. A credential is never stored
        here: name the environment variable that holds it (<span className="mono">ORRERY_SOURCE_…</span>).
      </p>
      <div className="admin-actions">
        <button className="btn sm primary" onClick={() => setEditing('new')} disabled={editing !== null}>Add a source</button>
      </div>
      <Problem text={problem} />
      {editing && (
        <SourceForm key={editing === 'new' ? 'new' : editing.id} initial={editing === 'new' ? null : editing} data={data}
          onDone={(saved) => {
            setEditing(null)
            if (saved) {
              push(`${saved.name} saved${saved.enabled ? '; it is checked at once' : ''}`, 'good')
              reload()
            }
          }} />
      )}
      <div className="admin-list">
        {data.records.map((s) => (
          <div key={s.id} className={`admin-card ${s.enabled ? '' : 'off'}`}>
            <div className="ac-h">
              <b>{s.name}</b> <span className="muted mono">{s.id}</span>
              <span className={`tag ${s.enabled ? 'verified' : ''}`}>{s.enabled ? 'on' : 'off'}</span>
              <span className="tag">{data.formats[s.format]?.title ?? s.format}</span>
              {s.built_in && <span className="tag">shipped with Orrery</span>}
              {s.tlp !== 'CLEAR' && <span className={`tag tlp ${s.tlp.toLowerCase().replace('+', '-')}`}>TLP:{s.tlp}</span>}
            </div>
            <div className="ac-b">
              <div className="mono" style={{ wordBreak: 'break-all' }}>{s.url || 'no address yet'}</div>
              <div>{every(s.interval)} — {s.why}</div>
              <div>terms: {s.terms}</div>
              <div>for {s.concerns === 'all' ? 'every member' : s.concerns.map(name).join(', ') || 'no member yet'}</div>
              {s.auth && <div>credential: <span className="mono">{s.auth.env}</span> ({s.auth.header ?? 'Authorization'})</div>}
            </div>
            <div className="ac-act">
              <button className="btn sm" disabled={busy === s.id} onClick={() => change(s, { enabled: !s.enabled }, `${s.name} turned ${s.enabled ? 'off' : 'on'}`)}>
                {busy === s.id ? <span className="spin" /> : null} Turn {s.enabled ? 'off' : 'on'}
              </button>
              <button className="btn sm" onClick={() => setEditing(s)} disabled={editing !== null}>Edit</button>
              {!s.built_in &&
                (removing === s.id ? (
                  <>
                    <button className="btn sm" onClick={() => remove(s)}>Confirm: remove {s.name}</button>
                    <button className="btn sm ghost" onClick={() => setRemoving(null)}>Keep it</button>
                  </>
                ) : (
                  <button className="btn sm ghost" onClick={() => setRemoving(s.id)}>Remove</button>
                ))}
            </div>
          </div>
        ))}
      </div>
    </>
  )
}

function json(text: string, what: string): Record<string, any> | undefined {
  if (!text.trim()) return undefined
  const v = JSON.parse(text)
  if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error(`${what}: an object`)
  return v
}

function SourceForm({ initial, data, onDone }: { initial: Source | null; data: SourceData; onDone: (saved: Source | null) => void }) {
  const [f, setF] = useState({
    id: initial?.id ?? '',
    name: initial?.name ?? '',
    format: initial?.format ?? 'csaf',
    enabled: initial?.enabled ?? false,
    url: initial?.url ?? '',
    page: initial?.page ?? '',
    interval: String(initial?.interval ?? 3600),
    floor: initial?.floor != null ? String(initial.floor) : '',
    plain_interval: initial?.plain_interval != null ? String(initial.plain_interval) : '',
    conditional: initial?.conditional == null ? '' : String(initial.conditional),
    why: initial?.why ?? '',
    terms: initial?.terms ?? '',
    terms_url: initial?.terms_url ?? '',
    all: (initial?.concerns ?? 'all') === 'all',
    concerns: initial?.concerns === 'all' || !initial ? ([] as string[]) : (initial.concerns as string[]),
    tlp: initial?.tlp ?? 'CLEAR',
    options: initial?.options && Object.keys(initial.options).length ? JSON.stringify(initial.options, null, 1) : '',
    authEnv: initial?.auth?.env ?? '',
    authHeader: initial?.auth?.header ?? '',
    authScheme: initial?.auth?.scheme ?? '',
    headers: initial?.headers && Object.keys(initial.headers).length ? JSON.stringify(initial.headers, null, 1) : '',
  })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const upd = (p: Partial<typeof f>) => setF({ ...f, ...p })
  const fmt = data.formats[f.format]
  const save = async () => {
    setProblem(null)
    let body: Record<string, any>
    try {
      body = {
        id: f.id, name: f.name, format: f.format, enabled: f.enabled, url: f.url, why: f.why, terms: f.terms,
        interval: Number(f.interval), concerns: f.all ? 'all' : f.concerns, tlp: f.tlp,
        conditional: f.conditional === '' ? null : f.conditional === 'true',
        ...(f.page ? { page: f.page } : {}), ...(f.terms_url ? { terms_url: f.terms_url } : {}),
        ...(f.floor ? { floor: Number(f.floor) } : {}), ...(f.plain_interval ? { plain_interval: Number(f.plain_interval) } : {}),
        options: json(f.options, 'options') ?? {},
        ...(f.authEnv ? { auth: { env: f.authEnv, ...(f.authHeader ? { header: f.authHeader } : {}), ...(f.authScheme ? { scheme: f.authScheme } : {}) } } : {}),
        ...(f.headers.trim() ? { headers: json(f.headers, 'headers') } : {}),
      }
    } catch (e: any) {
      setProblem(`Not valid JSON: ${e.message}`)
      return
    }
    setBusy(true)
    try {
      const saved = initial ? await api.put<Source>(`/admin/sources/${encodeURIComponent(initial.id)}`, body)
        : await api.post<Source>('/admin/sources', body)
      onDone(saved)
    } catch (e: any) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="admin-form" role="form" aria-label={initial ? `Edit ${initial.name}` : 'Add a source'}>
      <div className="wide"><b>{initial ? `Edit ${initial.name}` : 'Add a source'}</b>{fmt && <span className="muted"> · {fmt.reads}</span>}</div>
      <Field label="Id"><input type="text" value={f.id} disabled={!!initial} onChange={(e) => upd({ id: e.target.value })} placeholder="vendor_csaf" /></Field>
      <Field label="Name"><input type="text" value={f.name} onChange={(e) => upd({ name: e.target.value })} /></Field>
      <Field label="Format">
        <select value={f.format} disabled={!!initial?.built_in} onChange={(e) => upd({ format: e.target.value })}>
          {Object.entries(data.formats).map(([k, x]) => <option key={k} value={k}>{x.title}</option>)}
        </select>
      </Field>
      <Field label="On">
        <label className="admin-checks"><input type="checkbox" checked={f.enabled} onChange={(e) => upd({ enabled: e.target.checked })} /> read it</label>
      </Field>
      <div className="wide"><Field label="Address (https)"><input type="text" value={f.url} onChange={(e) => upd({ url: e.target.value })} /></Field></div>
      <Field label="Page people open (optional)"><input type="text" value={f.page} onChange={(e) => upd({ page: e.target.value })} /></Field>
      <Field label="Interval (seconds)"><input type="number" min={60} value={f.interval} onChange={(e) => upd({ interval: e.target.value })} /></Field>
      <Field label="Least interval after a failure (seconds)"><input type="number" min={60} value={f.floor} onChange={(e) => upd({ floor: e.target.value })} /></Field>
      <Field label="Interval without conditional requests (seconds)"><input type="number" value={f.plain_interval} onChange={(e) => upd({ plain_interval: e.target.value })} /></Field>
      <Field label="Answers conditional requests">
        <select value={f.conditional} onChange={(e) => upd({ conditional: e.target.value })}>
          <option value="">not known</option>
          <option value="true">yes</option>
          <option value="false">no</option>
        </select>
      </Field>
      <div className="wide"><Field label="Why this interval, within its terms"><input type="text" value={f.why} onChange={(e) => upd({ why: e.target.value })} /></Field></div>
      <div className="wide"><Field label="Terms of use"><input type="text" value={f.terms} onChange={(e) => upd({ terms: e.target.value })} /></Field></div>
      <Field label="Terms address (optional)"><input type="text" value={f.terms_url} onChange={(e) => upd({ terms_url: e.target.value })} /></Field>
      <Field label="TLP of what it gives">
        <select value={f.tlp} onChange={(e) => upd({ tlp: e.target.value })}>
          {data.levels.map((l) => <option key={l} value={l}>{l}</option>)}
        </select>
      </Field>
      <div className="wide">
        <Field label="Whom it concerns">
          <span className="admin-checks">
            <label><input type="checkbox" checked={f.all} onChange={(e) => upd({ all: e.target.checked })} /> every member</label>
            {!f.all && data.members.map((m) => (
              <label key={m.id}>
                <input type="checkbox" checked={f.concerns.includes(m.id)}
                  onChange={(e) => upd({ concerns: e.target.checked ? [...f.concerns, m.id] : f.concerns.filter((x) => x !== m.id) })} /> {m.name}
              </label>
            ))}
          </span>
        </Field>
      </div>
      <Field label="Credential: environment variable" hint="ORRERY_SOURCE_<NAME>; never the credential itself">
        <input type="text" value={f.authEnv} onChange={(e) => upd({ authEnv: e.target.value })} placeholder="ORRERY_SOURCE_ISAC_TOKEN" />
      </Field>
      <Field label="Credential header"><input type="text" value={f.authHeader} onChange={(e) => upd({ authHeader: e.target.value })} placeholder="Authorization" /></Field>
      <Field label="Credential scheme"><input type="text" value={f.authScheme} onChange={(e) => upd({ authScheme: e.target.value })} placeholder="Bearer" /></Field>
      <div className="wide">
        <Field label={`Options (JSON${fmt?.options.length ? `: ${fmt.options.join(', ')}` : ': none for this format'})`}>
          <textarea value={f.options} onChange={(e) => upd({ options: e.target.value })} style={{ minHeight: 40 }} />
        </Field>
      </div>
      <div className="wide">
        <Field label="Request headers (JSON, no credentials)"><textarea value={f.headers} onChange={(e) => upd({ headers: e.target.value })} style={{ minHeight: 40 }} /></Field>
      </div>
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
