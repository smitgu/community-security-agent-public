import { useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { Field, Problem, Reading } from './common'
import { isoOrNone, useAdmin, when } from './read'

export type TrustEntry = {
  id: string
  organization: string
  targets: string[]
  since: string
  until?: string
  basis: string
  approved_by: { sub?: string; name?: string }
  approved_at: string
}
type Provider = { id: string; name: string; organization: string | null; sample: boolean; targets: { id: string; name: string }[] }
type VerifierData = { records: TrustEntry[]; providers: Provider[]; members: { id: string; name: string }[]; names: Record<string, string> }

/** The trusted verifier list: which providers' results count, for which targets, since when, and on whose approval. A
 *  result is counted when its provider is listed for the need's target at the moment it is published: only such a
 *  result answers the need, and one for a need another organization asked is recorded as a verification contribution
 *  (once per provider and need). Every member sees the list (who can answer what); who approved each entry is shown
 *  here and kept in the history. */
export function VerifiersAdmin() {
  const { data, error, reload } = useAdmin<VerifierData>('/admin/verifiers')
  const push = useStore((s) => s.pushToast)
  const [editing, setEditing] = useState<TrustEntry | 'new' | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  if (error) return <Problem text={`The trusted verifier list could not be read: ${error}`} />
  if (!data) return <Reading what="the trusted verifier list" />
  const org = (id: string) => data.members.find((m) => m.id === id)?.name ?? id
  const target = (id: string) => data.names[id] ?? id
  const remove = async (e: TrustEntry) => {
    setProblem(null)
    try {
      await api.del(`/admin/verifiers/${encodeURIComponent(e.id)}`)
      push(`${org(e.organization)} taken off the list: its results from now on are not counted`, 'good')
      setRemoving(null)
      reload()
    } catch (err: any) {
      setProblem(err.message)
    }
  }
  return (
    <>
      <p className="admin-note">
        A provider declares in its profile what it operates, maintains or can verify; that lets it answer needs about those
        targets. Whether its answer counts is this list's: a result whose provider is listed for the need's target when it is
        published is <b>counted</b>, answers the need (a partial result, the part it covers) and, for a need another
        organization asked, is recorded as a verification contribution (once per provider and need). Any other result is
        published as <b>not on the list</b>: it is not a contribution, the need stays open,
        and its loss bound is never taken as a verified bound. A result about what its provider operates or maintains is
        that provider's own declaration (first party), counted or not. A change applies to results published from then on;
        those published before keep their verdict. Every member sees who can answer what; who approved each entry stays
        here.
      </p>
      <div className="admin-actions">
        <button className="btn sm primary" onClick={() => setEditing('new')} disabled={editing !== null}>Add a verifier</button>
      </div>
      <Problem text={problem} />
      {editing && (
        <VerifierForm key={editing === 'new' ? 'new' : editing.id} initial={editing === 'new' ? null : editing} data={data}
          onDone={(saved) => {
            setEditing(null)
            if (saved) {
              push(`${org(saved.organization)} is on the list for ${saved.targets.map(target).join(', ')}, approved by you`, 'good')
              reload()
            }
          }} />
      )}
      {!data.records.length && <div className="muted admin-note">No provider is on the list yet: no result published now is counted.</div>}
      <div className="admin-list">
        {data.records.map((e) => (
          <div key={e.id} className="admin-card">
            <div className="ac-h">
              <b>{org(e.organization)}</b> <span className="muted mono">{e.id}</span>
              {e.targets.map((t) => <span key={t} className="tag verified">{target(t)}</span>)}
            </div>
            <div className="ac-b">
              <div>
                since {when(e.since)}
                {e.until ? ` until ${when(e.until)}` : ''} · approved by {e.approved_by?.name ?? 'no one on record'} at {when(e.approved_at)}
              </div>
              <div>rests on: {e.basis}</div>
            </div>
            <div className="ac-act">
              <button className="btn sm" onClick={() => setEditing(e)} disabled={editing !== null}>Edit</button>
              {removing === e.id ? (
                <>
                  <button className="btn sm" onClick={() => remove(e)}>Confirm: take {org(e.organization)} off the list</button>
                  <button className="btn sm ghost" onClick={() => setRemoving(null)}>Keep it</button>
                </>
              ) : (
                <button className="btn sm ghost" onClick={() => setRemoving(e.id)}>Take off the list</button>
              )}
            </div>
          </div>
        ))}
      </div>
    </>
  )
}

function VerifierForm({ initial, data, onDone }: { initial: TrustEntry | null; data: VerifierData; onDone: (saved: TrustEntry | null) => void }) {
  const [organization, setOrganization] = useState(initial?.organization ?? '')
  // what its profile declares is ticked; any other target it is listed for is in the text field
  const first = new Set(data.providers.find((p) => p.organization === initial?.organization)?.targets.map((t) => t.id) ?? [])
  const [targets, setTargets] = useState<string[]>((initial?.targets ?? []).filter((t) => first.has(t)))
  const [other, setOther] = useState((initial?.targets ?? []).filter((t) => !first.has(t)).join(', '))
  const [since, setSince] = useState(initial?.since ?? '')
  const [until, setUntil] = useState(initial?.until ?? '')
  const [basis, setBasis] = useState(initial?.basis ?? '')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const provider = data.providers.find((p) => p.organization === organization)
  const declared = provider?.targets ?? []
  const listed = new Set(data.records.map((r) => r.organization))
  const save = async () => {
    setBusy(true)
    setProblem(null)
    const all = [...targets, ...other.split(',').map((x) => x.trim()).filter(Boolean)]
    const body = { organization, targets: [...new Set(all)], since: isoOrNone(since), until: isoOrNone(until), basis }
    try {
      const saved = initial ? await api.put<TrustEntry>(`/admin/verifiers/${encodeURIComponent(initial.id)}`, body)
        : await api.post<TrustEntry>('/admin/verifiers', body)
      onDone(saved)
    } catch (e: any) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="admin-form" role="form" aria-label={initial ? 'Change the entry' : 'Add a verifier'}>
      <div className="wide"><b>{initial ? 'Change the entry' : 'Add a verifier'}</b> <span className="muted">· you approve it as it stands; who you are is recorded with it</span></div>
      <Field label="Organization">
        <select aria-label="Organization" value={organization} disabled={!!initial} onChange={(e) => (setOrganization(e.target.value), setTargets([]))}>
          <option value="">choose…</option>
          {data.members.filter((m) => initial || !listed.has(m.id)).map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}{data.providers.some((p) => p.organization === m.id) ? '' : ' (declares nothing it can answer for)'}
            </option>
          ))}
        </select>
      </Field>
      <div className="wide">
        <Field label="Targets its results count for">
          <span className="admin-checks">
            {declared.map((t) => (
              <label key={t.id}>
                <input type="checkbox" checked={targets.includes(t.id)}
                  onChange={(e) => setTargets(e.target.checked ? [...targets, t.id] : targets.filter((x) => x !== t.id))} /> {t.name}
              </label>
            ))}
            {organization && !declared.length && <span className="muted">its profile declares nothing it operates, maintains or can verify</span>}
          </span>
        </Field>
      </div>
      <Field label="Other targets (ids, comma-separated)" hint="it can answer only for what its profile declares">
        <input type="text" value={other} onChange={(e) => setOther(e.target.value)} placeholder="lido" />
      </Field>
      <Field label="Since" hint="ISO time with its zone; empty: from now">
        <input type="text" value={since} onChange={(e) => setSince(e.target.value)} placeholder="2026-11-01T00:00:00Z" />
      </Field>
      <Field label="Until (optional)"><input type="text" value={until} onChange={(e) => setUntil(e.target.value)} /></Field>
      <div className="wide">
        <Field label="What the approval rests on" hint="its kind and its scope: members see it">
          <textarea aria-label="What the approval rests on" value={basis} onChange={(e) => setBasis(e.target.value)} style={{ minHeight: 46 }}
            placeholder="its kind (the community's own review of the member, or an external accreditation or certificate with its register and number) and its scope (requirement or standard, object, method, level)" />
        </Field>
      </div>
      <div className="wide">
        <Problem text={problem} />
        <div className="row">
          <button className="btn sm primary" disabled={busy || !organization} onClick={save}>
            {busy ? <span className="spin" /> : null} {initial ? 'Approve the change' : 'Approve and add'}
          </button>
          <button className="btn sm ghost" disabled={busy} onClick={() => onDone(null)}>Cancel</button>
        </div>
      </div>
    </div>
  )
}
