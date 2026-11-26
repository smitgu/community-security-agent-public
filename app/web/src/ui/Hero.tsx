import { useState } from 'react'
import { api } from '../api'
import { actFor, ordered } from '../acting'
import { openEntered } from '../navigate'
import { VIEW_LABEL, useViews } from '../roles'
import { useStore } from '../store'
import type { OrgChoice, Sample } from '../types'

/** The roles of the demo whose organization the person is not a member of: entered by the account the demo setup
 *  made its member, or marked as missing from the platform until setup runs again. */
function DemoWorkspaces({ list, username, error }: { list: Sample[]; username?: string | null; error?: string | null }) {
  if (!list.length && !error) return null
  const missing = list.filter((s) => !s.account || s.account === username)
  const by = new Map<string, Sample[]>()
  for (const s of list) if (s.account && s.account !== username) by.set(s.account, [...(by.get(s.account) ?? []), s])
  return (
    <details className="entry-details role-note">
      <summary>Demo workspaces</summary>
      <div className="role-help glass">
        {[...by].map(([account, roles]) => (
          <div key={account}>
            <span className="mono">{account}</span> · {roles.map((s) => `${s.role?.label ?? s.name} (${s.name})`).join(', ')}
          </div>
        ))}
        {missing.length > 0 && <div>Unavailable: {missing.map((s) => s.role?.label ?? s.name).join(', ')}</div>}
        {error && <div>{error}</div>}
      </div>
    </details>
  )
}

/** The first screen. A person acting for no organization chooses one: the main demo large, each other role the demo
 *  serves as a small button (every role is a sample organization the demo person is a member of, so entering a role
 *  is acting for that organization). Acting for one, it shows that organization's role, what it looks at first and
 *  its first step, with the other roles beside it. */
export function Hero() {
  const set = useStore((s) => s.set)
  const samples = useStore((s) => s.samples)
  const views = useViews()
  const items = useStore((s) => s.items)
  const classes = useStore((s) => s.classes)
  const auth = useStore((s) => s.auth)
  const trial = useStore((s) => !!s.installation?.trial)
  const bundle = useStore((s) => s.bundle)
  const error = useStore((s) => s.analysisError)
  const stopPending = useStore((s) => s.analysisStopPending)
  const push = useStore((s) => s.pushToast)
  const [busy, setBusy] = useState(false)
  const [switching, setSwitching] = useState<string | null>(null)
  const oid = bundle?.meta.id
  const orgs = ordered(auth?.organizations)
  const here = orgs.find((o) => o.alias === auth?.org)
  const main = orgs.find((o) => o.main)
  const retry = async () => {
    if (!oid || useStore.getState().analysisStopPending) return
    setBusy(true)
    try {
      useStore.getState().set({ progress: [], analysisError: null })
      await api.post(`/orgs/${oid}/analyze`, {})
      useStore.getState().set({ analyzing: true })
    } catch (e: any) {
      useStore.getState().set({ analysisError: String(e.message ?? e) })
    } finally {
      setBusy(false)
    }
  }
  const enter = async (o: OrgChoice) => {
    setSwitching(o.alias)
    try {
      await actFor(o.alias, o.role)
    } catch (e: any) {
      setSwitching(null)
      push(String(e.message ?? e), 'bad')
    }
  }
  const small = (list: OrgChoice[]) =>
    list.map((o) => (
      <button key={o.alias} className="btn sm role-btn" disabled={switching !== null} onClick={() => enter(o)}
        title={o.role?.looks_at ? `${o.role.label}: ${o.role.looks_at}` : `Act for ${o.name ?? o.alias}`}>
        {switching === o.alias ? <span className="spin" /> : null}
        {o.role?.label ?? o.name ?? o.alias}
        {o.role?.label ? <span className="muted"> · {o.name}</span> : null}
      </button>
    ))
  // the first step opens where the role works: its files and analysis, or the place its role looks at first
  const firstStep = () =>
    here?.role && !(here.role.screen === 'use' && (here.role.section ?? 'analysis') === 'analysis')
      ? openEntered(here.role)
      : set({ diveOpen: true })
  // the demo's roles whose organization the person is not a member of
  const notMine = samples.filter((x) => x.role && !orgs.some((o) => o.alias === x.id))

  return (
    <div className="hud hero fade-in">
      <div className="eyebrow">
        {trial ? (
          <>local trial · {items.length} threats · {classes.length} incident classes mapped</>
        ) : (
          <>
            <span className="dot live" /> live · {items.length} threats · {classes.length} incident classes mapped
          </>
        )}
      </div>
      <h2>{auth?.org ? auth.orgName ?? 'Research workspace' : 'Choose a workspace'}</h2>
      {!auth?.org ? (
        <>
          {main && (
            <button className="role-main glass" disabled={switching !== null} onClick={() => enter(main)}>
              <span className="kicker">Main demo{main.role?.label ? ` · ${main.role.label}` : ''}</span>
              <strong>{main.name ?? main.alias}</strong>
              <span className="role-action">{switching === main.alias ? <span className="spin" /> : null} Act for {main.name ?? main.alias} →</span>
            </button>
          )}
          {orgs.some((o) => !o.main) && (
            <div className="role-row">
              {main && <span className="muted">Other workspaces</span>}
              {small(orgs.filter((o) => !o.main))}
            </div>
          )}
          {!orgs.length && (
            <p className="entry-status">Ask your lab administrator for a workspace.</p>
          )}
          <DemoWorkspaces list={notMine} username={auth?.username} error={auth?.samplesError} />
        </>
      ) : (
        <>
          <p className="entry-status">{bundle?.job === 'running' ? 'Analysis in progress' :
            bundle?.triage ? 'Analysis ready' : 'Research workspace'}</p>
          {error && oid && (
            <div className="mp-err" style={{ marginBottom: 12 }}>
              The analysis of {bundle?.meta.name} did not finish: {error}
              <div className="row" style={{ gap: 8, marginTop: 8 }}>
                <button className="btn sm primary" disabled={busy || stopPending || !bundle?.meta.files.length} onClick={retry}>
                  {busy ? <span className="spin" /> : null} Retry the analysis
                </button>
                <button className="btn sm" onClick={() => set({ diveOpen: true })}>
                  Add documents
                </button>
              </div>
            </div>
          )}
          <div className="cta-row">
            <button className="btn primary big" onClick={() => set({ diveOpen: true })}>
              {bundle?.triage ? 'Open analysis →' : 'Open workspace →'}
            </button>
            <button className="btn big" onClick={() => set({ mode: 'share', shareSection: 'needs' })}
              title="Share: what this organization operates, maintains or can verify for others, and the needs about it">
              Community work
            </button>
          </div>
          {views.some((v) => v !== 'analysis') && (
            <div className="role-row">
              <span className="muted">Also in Use:</span>
              {views
                .filter((v) => v !== 'analysis')
                .map((v) => (
                  <button key={v} className="btn sm" onClick={() => set({ useView: v, collapsed: { ...useStore.getState().collapsed, panel: false } })}>
                    {VIEW_LABEL[v]}
                  </button>
                ))}
            </div>
          )}
          {orgs.length > 1 && (
            <div className="role-row">
              <span className="muted">Other roles:</span>
              {small(orgs.filter((o) => o.alias !== auth.org))}
            </div>
          )}
          {here?.role && (
            <details className="entry-details role-note">
              <summary>{here.role.label}</summary>
              <div className="role-help glass">
                {here.role.looks_at && <div>{here.role.looks_at}</div>}
                {here.role.first_step && <><div>{here.role.first_step}</div><button className="btn sm" onClick={firstStep}>Open role view →</button></>}
              </div>
            </details>
          )}
          <DemoWorkspaces list={notMine} username={auth.username} error={auth.samplesError} />
        </>
      )}
    </div>
  )
}
