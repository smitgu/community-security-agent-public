import { useState } from 'react'
import { api } from '../api'
import { shownStep, stepWords } from '../steps'
import { useStore } from '../store'
import { LiveText } from './LiveText'
import { loadOrg } from '../App'

/** Tools that look up shared records and their provenance. */
const SHARED_TOOLS = new Set([
  'advisories', 'advisory', 'threat_intel', 'relations', 'check_addresses', 'shared_records',
  'universal_search', 'prov_light_query', 'prov_browser', 'prov_read_content', 'analyze_prov_graph',
])

/** Tools that read the organization's own files. */
const FILE_TOOLS = new Set(['inventory', 'list_files', 'read_file', 'search_code'])

/** Show the agent's analysis steps, what it reads, and when its answer is checked. */
export function Progress() {
  const progress = useStore((s) => s.progress)
  const orgId = useStore((s) => s.orgId)
  const platformName = useStore((s) => s.installation?.platform?.name)
  const platform = platformName ?? 'the agent backend'
  const agentLabel = platformName ? `${platformName}'s agent` : 'Agent'
  const stopUnconfirmed = `Stop was requested, but ${platform} has not confirmed that the task ended. Press Stop again.`
  const stopPending = useStore((s) => s.analysisStopPending)
  const analysisError = useStore((s) => s.analysisError)
  const push = useStore((s) => s.pushToast)
  const [stopping, setStopping] = useState(false)
  const stop = async () => {
    if (!orgId) return
    const account = useStore.getState().auth
    const current = () => {
      const s = useStore.getState()
      return s.orgId === orgId && s.auth?.subject === account?.subject && s.auth?.org === account?.org
    }
    setStopping(true)
    try {
      // A pending stop can be retried.
      const r = await api.post<{ stopped: boolean; pending?: boolean; reason?: string; failed?: boolean; task_id?: string }>(`/orgs/${orgId}/analyze/stop`, {})
      if (!current()) return
      if (r.pending) useStore.getState().set({ analyzing: true, analysisStopPending: true,
        analysisTaskId: r.task_id ?? useStore.getState().analysisTaskId,
        analysisError: r.reason ?? stopUnconfirmed })
      if (!r.pending && (!r.stopped || r.reason)) push(r.reason ?? 'nothing to stop', r.failed ? 'bad' : 'info')
      // The same organization's authoritative read also recovers a terminal event missed by the live stream.
      await loadOrg(orgId)
    } catch (e: any) {
      if (current()) push(String(e.message ?? e), 'bad')
    } finally {
      setStopping(false)
    }
  }
  const agent = progress.filter((p) => p.step === 'agent')
  const tools = agent.filter((p) => p.info.kind === 'tool')
  const shared = tools.filter((p) => SHARED_TOOLS.has(p.info.tool)).length
  const reads = tools.filter((p) => FILE_TOOLS.has(p.info.tool)).length
  const reviews = agent.filter((p) => p.info.kind === 'review').length
  // the agent's own step number (``n``); ``step`` names the stage an event belongs to
  const step = agent.reduce((a, p) => Math.max(a, Number(p.info.n) || 0), 0)
  const note = progress.find((p) => p.step === 'reanalyze')?.info.note
  const failed = progress.find((p) => p.step === 'error')?.info
  const error = stopPending ? (analysisError ?? stopUnconfirmed) : failed?.error
  const recent = stopPending ? [] : agent.filter((p) => shownStep(String(p.info.kind), p.info.tool)).slice(-4).reverse()
  return (
    <div className="hud progress glass strong fade-in">
      <div className="pipeline">
        <div className="pstep active">
          <span className="orb" />
          {stopPending ? `Waiting for ${platform} to confirm Stop` : `${agentLabel} · step ${step || 1}`}
        </div>
        <div className="pstep done">
          <span className="orb" />
          {reads} read{reads === 1 ? '' : 's'} of your files
        </div>
        <div className="pstep done" style={{ color: '#d9ccff' }}>
          <span className="orb" />
          {shared} shared-record lookup{shared === 1 ? '' : 's'}
        </div>
        {reviews > 0 && (
          <div className="pstep done" style={{ color: '#ffd27a' }}>
            <span className="orb" />
            {reviews} self-check{reviews > 1 ? 's' : ''}
          </div>
        )}
        {(!error || stopPending) && (
          <button className="btn sm ghost" style={{ marginLeft: 'auto', pointerEvents: 'auto' }} disabled={stopping} onClick={stop}
            title="Stop the current turn and keep the stored analysis">
            {stopping ? <span className="spin" /> : null} Stop
          </button>
        )}
      </div>
      {!stopPending && <LiveText k={`org:${orgId}:reasoning`} label="reasoning" />}
      {!stopPending && <LiveText k={`org:${orgId}`} label="thinking" waiting={!error} />}
      <div className="plog" style={stopPending ? { height: 'auto', overflow: 'visible' } : undefined}>
        {error && <div style={{ color: '#ff8aa6' }}>› {error}</div>}
        {!stopPending && failed?.resolveInPlatform && (
          <div>› This run is waiting for a decision. {failed.resolveAt
            ? <a href={failed.resolveAt} target="_blank" rel="noreferrer">Open it in {platform}</a>
            : `Resolve it in ${platform}`}, signed in for this organization.</div>
        )}
        {note && !agent.length && <div>› {note}</div>}
        {recent.map((p, i) => (
          <div key={i} style={{ opacity: 1 - i * 0.22 }}>
            ›{' '}
            {p.info.kind === 'tool'
              ? `${stepWords(p.info.tool)}${p.info.input ? `: ${p.info.input}` : ''}`
              : p.info.kind === 'tool_start'
                ? `${stepWords(p.info.tool)}…`
                : p.info.kind === 'plan'
                  ? `${p.info.label ? `${p.info.label}: ` : ''}${p.info.text ?? ''}`
                  : p.info.kind === 'review'
                ? `answer checked against the files — ${p.info.problems?.length ?? 0} problem(s) sent back`
                : p.info.thought}
          </div>
        ))}
        {!agent.length && !note && !error && <div>› reading {progress.find((p) => p.step === 'start')?.info.files ?? ''} files…</div>}
      </div>
    </div>
  )
}
