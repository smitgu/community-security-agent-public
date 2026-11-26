import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { useStore, type ProfileEdit } from '../store'
import { loadFailed } from '../loads'
import { LiveText } from './LiveText'
import { TlpLegend } from './Tlp'
import { byText, utc } from '../decided'
import { endSentence } from '../platformState'
import { History } from './History'
import { MockReply } from './MockReply'
import type { By } from '../types'
import { useAsk } from './Ask'
import { OptionalModels, type OptionalModel } from './OptionalModels'

export type Profile = {
  llm?: string
  summary: string
  kind: string
  // its roles in the community, the main one first: its agents write for that reader
  roles?: string[]
  protects: { what: string; evidence: string[] }[]
  operates: { target: string; name: string; scope: string; packages: string[]; evidence: string[] }[]
  maintains: { target: string; name: string; scope: string; packages: string[]; evidence: string[] }[]
  can_verify: { what: string; how: string; evidence: string[] }[]
  sharing: {
    default_tlp: string
    approval: string
    auto_publish_green: boolean
    auto_publish_set?: { at: string; by: By }
    confidential_terms?: string[]
  }
  // the team's own remediation targets, hours per severity: one basis of each finding's act-by
  remediation_targets?: Record<string, number>
  at?: string
  source?: string
  drafted_because?: string
}

export const ROLES = ['protocol developer', 'operator', 'integrator', 'service provider', 'supervisor', 'auditor', 'researcher',
  'standards body', 'verifier']
/** What saving the profile publishes, TLP:GREEN, to every member (its entry in the provider directory). */
type Directory = {
  tlp: string
  published: boolean
  name: string | null
  modules: { target: string; name: string; packages?: string[] }[]
  methods: string[]
  publicationWait?: string | null
}
const SHARED = 'This part is shared with all members (TLP:GREEN), in the provider directory, when you save'

/** An edit of the organization's profile, kept in the store until it is saved, cancelled or discarded (null). */
function putEdit(oid: string, e: ProfileEdit | null) {
  const st = useStore.getState()
  st.set({ profileEdits: { ...st.profileEdits, [oid]: e } })
}
/** An edit that starts from the saved profile or from a draft waiting for confirmation, as it is now. */
const beginEdit = (oid: string, from: Profile, kind: ProfileEdit['from']) =>
  putEdit(oid, { edit: JSON.parse(JSON.stringify(from)), from: kind, base: JSON.stringify(from) })

/** The organization's profile: the roles it plays, read by its agents. An edit not saved yet is kept in the store, per
 *  organization (``profileEdits``), so it is still there after a look at another tab or screen; it ends when it is
 *  saved, cancelled or discarded. A newer draft, or the profile saved meanwhile, never replaces it unasked: the member
 *  is told, and chooses. */
export function ProfileTab() {
  const oid = useStore((s) => s.orgId)!
  const profile = useStore((s) => s.profiles[oid])
  const pending = useStore((s) => s.profileDrafts[oid])
  const job = useStore((s) => s.profileJobs[oid])
  const editing = useStore((s) => s.profileEdits[oid] ?? null)
  const push = useStore((s) => s.pushToast)
  const edit = editing?.edit ?? null
  const startEdit = (from: Profile, kind: ProfileEdit['from']) => beginEdit(oid, from, kind)
  const setEdit = (e: Profile) => putEdit(oid, { ...useStore.getState().profileEdits[oid]!, edit: e })
  const endEdit = () => putEdit(oid, null)
  const [dir, setDir] = useState<Directory | null>(null)
  const [replaced, setReplaced] = useState<Replaced[]>([])
  useEffect(() => {
    api
      .get<{ profile: Profile | null; draft?: Profile | null; job?: string; directory?: Directory; replaced_in_shares?: Replaced[] }>(
        `/orgs/${oid}/profile`,
      )
      .then((d) => {
        const st = useStore.getState()
        st.set({ profiles: { ...st.profiles, [oid]: d.profile }, profileDrafts: { ...st.profileDrafts, [oid]: d.draft ?? null } })
        setDir(d.directory ?? null)
        setReplaced(d.replaced_in_shares ?? [])
      })
      .catch(loadFailed('your profile'))
  }, [oid, profile?.at])
  // a draft waiting for confirmation opens for review: the team saves it as it is, edits it first, or discards it. An
  // edit in progress stays: the same draft fetched again changes nothing, and an edit not changed yet gives way to a
  // newer draft; one the member changed is kept, and the newer draft is offered (``newer``)
  const idle = !editing
  useEffect(() => {
    if (!pending) return
    const cur = useStore.getState().profileEdits[oid]
    if (!cur || (JSON.stringify(cur.edit) === cur.base && !(cur.from === 'draft' && cur.base === JSON.stringify(pending))))
      beginEdit(oid, pending, 'draft')
  }, [pending, idle, oid])
  const newer = !!pending && !!editing && !(editing.from === 'draft' && editing.base === JSON.stringify(pending))
  // the profile was saved meanwhile (another member, or a draft confirmed elsewhere) while this edit of it was open
  const savedMeanwhile = !!editing && editing.from === 'profile' && !!profile && JSON.parse(editing.base).at !== profile.at
  const fromDraft = editing?.from === 'draft'
  const draft = async () => {
    try {
      useStore.getState().set({ profileJobs: { ...useStore.getState().profileJobs, [oid]: 'running' } })
      await api.post(`/orgs/${oid}/profile/draft`)
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const save = async () => {
    if (!edit) return
    try {
      const d = await api.put<{ profile: Profile; directory?: Directory }>(`/orgs/${oid}/profile`, { profile: edit, confirm_draft: fromDraft })
      const st = useStore.getState()
      st.set({ profiles: { ...st.profiles, [oid]: d.profile }, profileDrafts: { ...st.profileDrafts, [oid]: null } })
      setDir(d.directory ?? null)
      endEdit()
      push('Profile saved · the analysis follows it', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const discard = async () => {
    try {
      await api.del(`/orgs/${oid}/profile/draft`)
      const st = useStore.getState()
      st.set({ profileDrafts: { ...st.profileDrafts, [oid]: null } })
      endEdit()
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const p = edit ?? profile
  const running = job === 'running'
  return (
    <div className="profile-tab">
      <p className="muted" style={{ margin: '2px 4px 10px', fontSize: 11.5 }}>
        What this organization protects, and what it operates or maintains that others depend on. Its agents read this. For
        what it operates or maintains, needs from others reach it, and it can answer them: a role, not a kind of organization.
      </p>
      <ExternalModel oid={oid} />
      {newer && pending && (
        <div className="pf-draft newer">
          <b>
            A newer draft arrived{pending.drafted_because ? `, ${pending.drafted_because}` : ''}.
          </b>{' '}
          Your changes are kept. Saving them settles that draft (it is not kept); or{' '}
          <button className="btn sm ghost" onClick={() => startEdit(pending, 'draft')}>
            Open the newer draft
          </button>{' '}
          (your changes are replaced).
        </div>
      )}
      {savedMeanwhile && profile && (
        <div className="pf-draft newer">
          <b>The profile was saved meanwhile{profile.source ? ` (${profile.source})` : ''}.</b> Your changes are kept: saving
          them replaces it; or{' '}
          <button className="btn sm ghost" onClick={() => startEdit(profile, 'profile')}>
            Start again from the saved profile
          </button>{' '}
          (your changes are replaced).
        </div>
      )}
      {pending && !newer && (
        <div className="pf-draft">
          <b>
            {pending.source?.startsWith('proposed by the agent') ? 'Changed by your agent' : 'Drafted from your documents'}
            {pending.drafted_because ? `, ${pending.drafted_because}` : ''}.
          </b>{' '}
          Nothing is saved or shared until you confirm it: review it below, change what is wrong, then save it (saving
          publishes what is marked shared with all members), or discard it.
        </div>
      )}
      <div className="pf-act">
        <button className="btn sm" onClick={draft} disabled={running}>
          {running ? <span className="spin" /> : null} {profile ? 'Draft again from the files' : 'Draft from the files'}
        </button>
        {profile && !edit && (
          <button className="btn sm ghost" onClick={() => startEdit(profile, 'profile')}>
            Edit
          </button>
        )}
        {edit && (
          <>
            <button className="btn sm primary" onClick={save}>
              {fromDraft ? 'Save this profile' : 'Save'}
            </button>
            <button className="btn sm ghost" onClick={fromDraft ? discard : endEdit}>
              {fromDraft ? 'Discard the draft' : 'Cancel'}
            </button>
          </>
        )}
      </div>
      {running && <LiveText k={`profile:${oid}`} label="reading your files" waiting />}
      {!p && !running && <div className="empty">No profile yet.</div>}
      {p && (
        <div className="pf">
          <MockReply model={p.llm} />
          <Field label="Summary" value={p.summary} edit={!!edit} onChange={(v) => setEdit({ ...edit!, summary: v })} />
          <Field label="Business" value={p.kind} edit={!!edit} onChange={(v) => setEdit({ ...edit!, kind: v })} />
          <Roles roles={p.roles ?? []} edit={!!edit} onChange={(r) => setEdit({ ...edit!, roles: r })} />
          <Rows label="Protects" rows={p.protects.map((x) => x.what)} />
          <RoleRows
            label="Operates for others"
            shared
            rows={p.operates}
            edit={!!edit}
            onChange={(rows) => setEdit({ ...edit!, operates: rows })}
          />
          <RoleRows
            label="Maintains for others"
            shared
            rows={p.maintains}
            edit={!!edit}
            onChange={(rows) => setEdit({ ...edit!, maintains: rows })}
          />
          <Rows label="Can verify for others" shared rows={p.can_verify.map((x) => `${x.what}${x.how ? ` — ${x.how}` : ''}`)} />
          <DirectoryEntry dir={dir} editing={!!edit} />
          <Confidential
            terms={p.sharing.confidential_terms ?? []}
            edit={!!edit}
            onChange={(t) => setEdit({ ...edit!, sharing: { ...edit!.sharing, confidential_terms: t } })}
            replaced={replaced}
          />
          <div className="pf-row">
            <div className="k">
              Sharing <TlpLegend compact />
            </div>
            <div className="v">
              {edit ? (
                <>
                  default TLP{' '}
                  <select
                    value={edit.sharing.default_tlp}
                    onChange={(e) => setEdit({ ...edit, sharing: { ...edit.sharing, default_tlp: e.target.value } })}
                  >
                    {['CLEAR', 'GREEN', 'AMBER', 'AMBER+STRICT', 'RED', 'unknown'].map((t) => (
                      <option key={t}>{t}</option>
                    ))}
                  </select>
                </>
              ) : (
                <>
                  default TLP {p.sharing.default_tlp} · approval: {p.sharing.approval || 'unknown'}
                </>
              )}
              <AutoPublish oid={oid} on={!!profile?.sharing.auto_publish_green} set={profile?.sharing.auto_publish_set} />
            </div>
          </div>
          <Targets
            value={p.remediation_targets ?? {}}
            edit={!!edit}
            onChange={(t) => setEdit({ ...edit!, remediation_targets: t })}
          />
          {p.source && (
            <div className="muted" style={{ fontSize: 10.5, marginTop: 6 }}>
              {p.source}
              {p.at ? ` · ${utc(p.at)}` : ''}
            </div>
          )}
          {/* saving publishes the directory entry: who saved it, and who switched publishing without a click */}
          <History oid={oid} subject="profile" id={oid} version={p.at ?? ''} title="History of the profile" />
          <History oid={oid} subject="rule" id="auto_publish_green" version={profile?.sharing.auto_publish_set?.at ?? ''}
            title="History of publishing GREEN items without approval" />
        </div>
      )}
    </div>
  )
}

type ExternalView = {
  panel: string
  terms: number
  minimum: string | null
  optional_model_pages?: Record<string, string>
  readiness: {
    ready?: boolean
    provider?: string
    model?: string
    source?: string
    allowed?: string[] | null
    problem?: string
    pseudonymization?: { preset?: string; decided_by?: string; available?: boolean } | null
    optional_models?: { models: OptionalModel[] } | null
  } | null
  settings: { last_change?: { by?: string; at?: string; reason?: string } | null } | null
  settings_error?: string
  admin: boolean | null
}

// the pseudonymization presets of the connected platform, loosest first
const PRESETS = ['off', 'audit', 'standard', 'strict']

/** Show the preset, its source, and how the current setting prepares external model requests. */
function ExternalModel({ oid }: { oid: string }) {
  const [c, setC] = useState<ExternalView | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [read, setRead] = useState(0)
  const refresh = useCallback(() => setRead(n => n + 1), [])
  const platform = useStore((s) => s.installation?.platform?.name)
  const panelName = platform ? `${platform}’s Organization panel` : 'the Organization panel'
  useEffect(() => {
    api.get<ExternalView>(`/orgs/${oid}/external-model`).then(setC).catch((e) => setErr(String(e.message ?? e)))
  }, [oid, read])
  if (err) return <div className="pf-row external-model"><div className="k">External model</div><div className="v mp-err">{err}</div></div>
  if (!c) return null
  const r = c.readiness
  const p = r?.pseudonymization
  // Orrery's minimum governs each call where the settings resolve a looser preset, or do not say one
  const raised = !!c.minimum && PRESETS.indexOf(p?.preset ?? '') < PRESETS.indexOf(c.minimum)
  const preset = raised ? c.minimum : p?.preset
  // off and audit: the platform sends the calls as written, the terms unreplaced (docs/USING.md, What the external model sees)
  const asWritten = preset === 'off' || preset === 'audit'
  const last = c.settings?.last_change
  return (
    <div className="pf-row external-model">
      <div className="k">External model</div>
      <div className="v">
        <div>
          pseudonymization <b>{preset}</b>
          <span className="muted"> · {raised ? 'Orrery’s minimum for each call' : `decided by ${p?.decided_by}`}</span>
        </div>
        <div className={asWritten ? 'mp-err' : 'muted'} style={{ fontSize: 11 }}>
          {c.terms} confidential term{c.terms === 1 ? '' : 's'} derived from the files go{c.terms === 1 ? 'es' : ''} with each request
          {asWritten
            ? `. The ${preset} preset sends the files’ text as written. Administrators choose a pseudonymization preset in ${panelName}.`
            : '. Pseudonymization replaces those terms for this run.'}
          {raised ? ` Orrery names ${c.minimum} for each call unless the organization’s administrators choose to send its calls as written.` : ''}
          {r?.allowed ? ` Models allowed: ${r.allowed.join(', ')}.` : ' The organization restricts no model.'}
          {r?.ready === false && r.problem ? ` The agent cannot answer: ${endSentence(r.problem)}` : ''}
          {c.settings_error ? ` Its settings could not be read: ${c.settings_error}.` : ''}
          {last?.at ? ` Last saved ${utc(last.at)}${last.by ? ` by ${last.by}` : ''}.` : ''}
        </div>
        <OptionalModels oid={oid} models={r?.optional_models?.models} pages={c.optional_model_pages} onSettled={refresh} />
        {c.panel && <div style={{ fontSize: 11.5, marginTop: 4 }}>
          <a href={c.panel} target="_blank" rel="noreferrer">
            {c.admin ? `Choose in ${panelName}` : panelName}
          </a>
          {c.admin ? '' : <span className="muted"> · its administrators choose this there</span>}
        </div>}
      </div>
    </div>
  )
}

/** Publishing CLEAR and GREEN shares without a click: the team's own switch. Only this explicit action
 *  changes it; a profile the agent drafts or a general edit keeps it as it is. */
function AutoPublish({ oid, on, set }: { oid: string; on: boolean; set?: { at: string; by: By } }) {
  const push = useStore((s) => s.pushToast)
  const [busy, setBusy] = useState(false)
  const [ask, asking] = useAsk()
  const flip = async () => {
    const next = !on
    if (
      next &&
      !(await ask({
        question: 'Publish TLP:CLEAR and GREEN shares as soon as your agent drafts them, without your approval?',
        detail: 'AMBER and stricter shares, and drills, still wait for a click.',
        action: 'Publish without approval',
      }))
    )
      return
    setBusy(true)
    try {
      const d = await api.put<{ profile: Profile }>(`/orgs/${oid}/profile/auto-publish`, { auto_publish_green: next })
      useStore.getState().set({ profiles: { ...useStore.getState().profiles, [oid]: d.profile } })
      push(next ? 'GREEN shares are now published without approval' : 'Every share now waits for your approval', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div style={{ marginTop: 4 }}>
      <label title="Only your team changes this, here; your agent never does">
        <input type="checkbox" checked={on} disabled={busy} onChange={flip} /> publish GREEN items without approval
      </label>
      {asking}
      {set?.at && (
        <span className="muted" style={{ fontSize: 10.5 }}>
          {' '}
          · set by {byText(set.by)} {utc(set.at)}
        </span>
      )}
    </div>
  )
}

/** Its roles in the community, the main one first: the reader its agents write for (what to put first, and how). */
function Roles({ roles, edit, onChange }: { roles: string[]; edit: boolean; onChange: (r: string[]) => void }) {
  const main = roles[0] ?? ''
  return (
    <div className="pf-row">
      <div className="k" title="Its agents put first, and word, what this reader needs">
        Roles
      </div>
      <div className="v">
        {edit ? (
          <>
            main{' '}
            <select value={main} onChange={(e) => onChange([e.target.value, ...roles.filter((r) => r !== e.target.value)].filter(Boolean))}>
              <option value="">—</option>
              {ROLES.map((r) => (
                <option key={r}>{r}</option>
              ))}
            </select>
            <div className="pf-roles">
              {ROLES.filter((r) => r !== main).map((r) => (
                <label key={r}>
                  <input
                    type="checkbox"
                    checked={roles.includes(r)}
                    disabled={!main}
                    onChange={(e) => onChange(e.target.checked ? [...roles, r] : roles.filter((x) => x !== r))}
                  />{' '}
                  {r}
                </label>
              ))}
            </div>
          </>
        ) : roles.length ? (
          <div>
            <b>{main}</b>
            {roles.length > 1 ? <span className="muted"> · also {roles.slice(1).join(', ')}</span> : null}
          </div>
        ) : (
          <span className="muted">not set: its agents write for no particular reader</span>
        )}
      </div>
    </div>
  )
}

function Field({ label, value, edit, onChange }: { label: string; value: string; edit: boolean; onChange: (v: string) => void }) {
  return (
    <div className="pf-row">
      <div className="k">{label}</div>
      <div className="v">{edit ? <textarea value={value} onChange={(e) => onChange(e.target.value)} rows={2} /> : value || '—'}</div>
    </div>
  )
}

type Replaced = { value: string; type: string; source: string }

/** What is replaced by placeholders in everything the organization shares: the team's own confidential terms
 *  (whatever the TLP), and what Orrery finds internal in its analysis, files and controls (as the TLP requires). */
const SEVERITIES = ['critical', 'high', 'medium', 'low']

/** The team's remediation targets: within how many hours a finding of each severity must be acted on. Optional;
 *  each finding's act-by is the earliest of these and the exploitation signals (CISA KEV, EPSS, incidents). */
function Targets({ value, edit, onChange }: { value: Record<string, number>; edit: boolean; onChange: (t: Record<string, number>) => void }) {
  const set = Object.entries(value).filter(([, h]) => h > 0)
  return (
    <div className="pf-row">
      <div className="k">Remediation targets</div>
      <div className="v">
        {edit ? (
          <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
            {SEVERITIES.map((k) => (
              <label key={k} style={{ fontSize: 11.5 }}>
                {k}{' '}
                <input
                  type="number"
                  min={1}
                  style={{ width: 64 }}
                  placeholder="h"
                  value={value[k] ?? ''}
                  onChange={(e) => {
                    const n = Number(e.target.value)
                    const next = { ...value }
                    if (e.target.value && Number.isFinite(n) && n > 0) next[k] = n
                    else delete next[k]
                    onChange(next)
                  }}
                />{' '}
                h
              </label>
            ))}
          </div>
        ) : set.length ? (
          <div>{set.map(([k, h]) => `${k} within ${h} h`).join(' · ')}</div>
        ) : (
          <div className="muted">None set: each finding's act-by comes from exploitation signals only.</div>
        )}
        <div className="muted" style={{ fontSize: 10.5 }}>
          A finding's act-by is the earliest of these and what the sources say: listed as exploited in the wild (CISA KEV)
          or happening now means now; an EPSS score or a public exploit sets hours to days. Without any, it says so.
        </div>
      </div>
    </div>
  )
}

function Confidential({ terms, edit, onChange, replaced }: { terms: string[]; edit: boolean; onChange: (t: string[]) => void; replaced: Replaced[] }) {
  const [open, setOpen] = useState(false)
  const found = replaced.filter((r) => r.type !== 'TERM')
  return (
    <div className="pf-row">
      <div className="k">Never shared as it is</div>
      <div className="v">
        {edit ? (
          <textarea
            rows={3}
            placeholder="one per line: people, projects, internal names"
            value={terms.join('\n')}
            onChange={(e) => onChange(e.target.value.split('\n'))}
          />
        ) : terms.length ? (
          <div>{terms.join(' · ')}</div>
        ) : (
          <div className="muted">No confidential terms of your own yet (Edit to add people, projects, internal names).</div>
        )}
        <div className="muted" style={{ fontSize: 10.5 }}>
          Your terms are replaced by placeholders in everything you share, whatever its TLP. Orrery also replaces what it finds
          internal to you as each share's TLP requires{' '}
          <button className="linkish" onClick={() => setOpen(!open)}>
            ({found.length} found{open ? ', hide' : ', show'})
          </button>
          ; you see the result before you approve.
        </div>
        {open && (
          <div className="ph-list">
            {found.map((r) => (
              <div key={`${r.type}:${r.value}`} className="ph-row">
                <span>
                  {r.value} <span className="muted">· {r.type.toLowerCase()} · {r.source}</span>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

/** Show the directory entry and any pending publication message. */
function DirectoryEntry({ dir, editing }: { dir: Directory | null; editing: boolean }) {
  return (
    <div className="pf-row pf-shared">
      <div className="k">
        Shared with all members <span className="tag tlp green">TLP:GREEN</span>
      </div>
      <div className="v">
        <div className="muted">
          {editing
            ? 'When you save, what you operate, maintain or can verify (each name, entity and package) and how you verify are published to every member, with your name, so that needs about them reach you. Nothing else of the profile leaves your organization.'
            : 'Published to every member, with your name, so that needs about these reach you. Nothing else of the profile leaves your organization.'}
        </div>
        {dir?.published ? (
          <>
            <div>
              Name: <b>{dir.name}</b>
            </div>
            {dir.modules.map((m) => (
              <div key={m.target}>
                {m.name} <span className="muted">({m.target})</span>
                {m.packages?.length ? <span className="muted"> · packages {m.packages.join(', ')}</span> : null}
              </div>
            ))}
            {!!dir.methods.length && <div>How you verify: {dir.methods.join('; ')}</div>}
            {dir.publicationWait && <div className="mp-err">Directory publication is pending. {endSentence(dir.publicationWait)}.</div>}
          </>
        ) : (
          <div>Nothing yet: the profile names nothing you operate, maintain or can verify for others.</div>
        )}
      </div>
    </div>
  )
}

function SharedTag({ on }: { on?: boolean }) {
  return on ? (
    <span className="tag" title={SHARED}>
      shared with all members
    </span>
  ) : null
}

function Rows({ label, rows, shared }: { label: string; rows: string[]; shared?: boolean }) {
  return (
    <div className="pf-row">
      <div className="k">
        {label} <SharedTag on={shared} />
      </div>
      <div className="v">{rows.length ? rows.map((r, i) => <div key={i}>{r}</div>) : '—'}</div>
    </div>
  )
}

function RoleRows({
  label,
  rows,
  edit,
  onChange,
  shared,
}: {
  label: string
  rows: Profile['operates']
  edit: boolean
  onChange: (r: Profile['operates']) => void
  shared?: boolean
}) {
  return (
    <div className="pf-row">
      <div className="k">
        {label} <SharedTag on={shared} />
      </div>
      <div className="v">
        {!rows.length && !edit && '—'}
        {rows.map((r, i) => (
          <div key={i} className="pf-role">
            {edit ? (
              <>
                <input value={r.target} placeholder="entity id" onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, target: e.target.value } : x)))} />
                <input value={r.name} placeholder="name" onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                <button className="linkish" onClick={() => onChange(rows.filter((_, j) => j !== i))}>
                  remove
                </button>
              </>
            ) : (
              <>
                <b>{r.name}</b> <span className="muted">({r.target})</span>
                {(r as any).known === true && <span className="tag good" title="A known entity: needs others disclose about it reach you">matches needs</span>}
                {(r as any).known === false && <span className="tag" title="Your own service: no known entity, so others' needs name it only if they know it">own service</span>}
                {r.scope ? <span className="muted"> — {r.scope}</span> : null}
              </>
            )}
          </div>
        ))}
        {edit && (
          <button className="linkish" onClick={() => onChange([...rows, { target: '', name: '', scope: '', packages: [], evidence: [] }])}>
            + add
          </button>
        )}
      </div>
    </div>
  )
}
