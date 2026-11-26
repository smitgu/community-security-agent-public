import { useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError } from '../api'
import { useStore } from '../store'
import { LiveText } from './LiveText'
import { Markdown } from './Markdown'
import { BasisRow, named } from './Refs'
import { SignOff, type SignOffInfo } from './SignOff'
import { byText } from '../decided'
import { openShare } from '../navigate'
import { REVIEWED_IN_SHARE } from '../requests'
import type { By } from '../types'
import { draftKey, readDraft, saveDraft, useSavedDraft } from '../drafts'
import { receiptDeadline } from '../toastQueue'
import { count } from '../count'
import { shownStep, stepWords } from '../steps'
import { modelName } from '../modelNames'
import { isMockReply, MockReply } from './MockReply'
import { OptionalModelRefusal } from './OptionalModels'

/** An action the agent prepared that reaches others or runs in the organization's systems, waiting for a member. What
 *  reaches others (publishing a share, disclosing a need, claiming a need, publishing a result) is reviewed and approved
 *  in Share, on the exact draft or need it is about; a step of a plan is approved here, after its sign-off (its files'
 *  words, confirmed before it runs). ``args``: what it is about, as prepared; a drafted result carries what Orrery
 *  checked of its sources and its text as it would leave (``checked``, ``unfound``, ``outgoing``). Once decided, it
 *  says who decided it. */
export type Approval = {
  id: string
  action: string
  summary: string
  status: 'pending' | 'done' | 'declined' | 'error'
  args?: Record<string, any>
  result?: any
  signoff?: SignOffInfo
  unfound?: number
  checked?: any
  outgoing?: any
  decided_by?: By
}

// over: a shared-record publication or live Task decision wait that has ended
type ChatStep = {
  kind: string; tool?: string; input?: string; thought?: string; problems?: string[]; label?: string; text?: string
  over?: boolean; optional_model?: string; notice?: string
  step?: number; url?: string | null; summary?: string | null
}
export type ChatTurn = {
  id?: string
  at?: string
  question: string
  // not-completed: the backend refused or paused the turn before answering; stopped: Stop ended it
  status: 'running' | 'done' | 'error' | 'not-completed' | 'stopped'
  // Stop remains retryable until the backend confirms that the task has ended.
  stop_pending?: boolean | null
  task_id?: string | null
  context_id?: string | null
  code?: string
  session?: string | null
  resolveInPlatform?: boolean | null
  // the backend's link to the conversation or decision, when available
  resolveAt?: string | null
  answer?: string
  citations?: (string | { ref: string; fact?: string; quote?: string })[]
  approvals?: Approval[]
  missing?: string[]
  suggested?: string[]
  steps?: ChatStep[]
  seconds?: number
  llm?: string
  error?: string
  // an answer that stopped at its length limit: still the answer, with the backend's line for it (its cut_answer) and,
  // on the last one, Continue, which asks what the line says continues it
  cut?: { notice: string; continue?: { message: string } }
}

/** The conversation ``key`` as the server holds it now. A turn that ended while the live stream was down shows its
 *  answer (or why it has none), and what the model was writing for it is put away once no answer is being written. */
const reading = new Map<string, symbol>()
export async function loadChat(key: string) {
  const account = useStore.getState().auth
  const selected = useStore.getState().chatConversations[key]
  const scope = `${account?.subject}:${account?.org}:${key}`, request = Symbol()
  reading.set(scope, request)
  const current = () => {
    const s = useStore.getState()
    return reading.get(scope) === request && account?.subject === s.auth?.subject && account?.org === s.auth?.org &&
      selected?.id === s.chatConversations[key]?.id
  }
  useStore.getState().set({ chatLoading: { ...useStore.getState().chatLoading, [key]: true } })
  try {
    let r: { turns: ChatTurn[]; running: boolean; conversation?: Conversation }
    try {
      r = await api.get(`/chat?key=${encodeURIComponent(key)}${selected ? `&conversation=${encodeURIComponent(selected.id)}` : ''}`)
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 404 || !selected || !current()) throw e
      // A deleted/withdrawn selection is not an outage. Continue in a new private conversation, without retargeting
      // the question to an unrelated earlier history. Recheck ownership after each request.
      r = await api.post('/chat/conversations', { key })
      if (!current()) return
      const from = draftKey(account?.subject, account?.org, 'chat', key, selected.id)
      const to = draftKey(account?.subject, account?.org, 'chat', key, r.conversation!.id)
      saveDraft(to, readDraft(from, '')); saveDraft(from, null)
      useStore.getState().pushToast('That conversation is no longer available. A new conversation is ready; your draft is kept.', 'info')
    }
    if (!current()) return
    const s = useStore.getState()
    if (r.conversation) s.set({ chatConversations: { ...s.chatConversations, [key]: r.conversation } })
    if (!r.running) {
      s.clearLive(`chat:${key}`)
      s.clearLive(`chat:${key}:reasoning`)
    }
    s.setChat(key, r.turns)
    return r
  } finally {
    const s = useStore.getState()
    if (reading.get(scope) === request && account?.subject === s.auth?.subject && account?.org === s.auth?.org) {
      s.set({ chatLoading: { ...s.chatLoading, [key]: false } })
      reading.delete(scope)
    }
  }
}

function searchRefusal(turn: ChatTurn) {
  return turn.steps?.find(step => step.optional_model === 'document-search' && step.notice)?.notice
}

type Conversation = { id: string; title: string; read_only?: boolean }

const STARTERS: Record<string, string[]> = {
  org: ['What must we do right now?', 'If our hot wallet key leaked right now, what exactly would we run, and as whom?',
    'What must we act on first, and by when?', 'What did the community publish that affects us?'],
  verifier: ['Which open needs can we answer from our own modules and data?', 'Who depends on what we maintain?',
    'What would we need to publish to answer the most valuable need?'],
}


/** Free conversation with this member's Orrery agent (an institution, or a verification provider). */
export function ChatDock() {
  const mode = useStore((s) => s.mode)
  const orgId = useStore((s) => s.orgId)
  const subject = useStore((s) => s.auth?.subject)
  const open = useStore((s) => s.chatOpen)
  const chats = useStore((s) => s.chats)
  const selected = useStore((s) => s.chatConversations)
  const loading = useStore((s) => s.chatLoading)
  const set = useStore((s) => s.set)
  const push = useStore((s) => s.pushToast)
  const platformName = useStore((s) => s.installation?.platform?.name)
  const platform = platformName || 'the platform'
  // Use and Share keep their own conversations: the organization's own defense, and its provider side (org-<id>, also
  // before its profile names a role)
  const key = !orgId ? null : mode === 'use' ? `org:${orgId}` : mode === 'share' ? `verifier:org-${orgId}` : null
  const kind = key?.split(':')[0] ?? 'org'
  const chat = key ? chats[key] : undefined
  const conversation = key ? selected[key] : undefined
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [renaming, setRenaming] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const uncertain = useRef(new Map<string, { question: string; previous: Set<string> }>())
  const inputKey = draftKey(subject, orgId, 'chat', key ?? '', conversation?.id ?? 'new')
  const [text, setText] = useSavedDraft(inputKey, '')
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})
  const end = useRef<HTMLDivElement>(null)
  const ownsView = () => useStore.getState().auth?.subject === subject && useStore.getState().orgId === orgId
  const offerUndo = (previous: Conversation, receipt: { undo_until: number; server_now: number; undo_token: string }, started: number) => {
    const expiresAt = receiptDeadline(receipt, started)
    if (expiresAt <= performance.now()) return
    push('Conversation deleted', 'info', { label: 'Undo', key: `${subject}:${key}:${previous.id}:${receipt.undo_token}`, expiresAt, run: async () => {
      if (!ownsView()) throw new Error('Sign in to the same organization to restore this conversation.')
      const opened = useStore.getState().chatConversations[key!]?.id
      await api.post(`/chat/conversations/${encodeURIComponent(previous.id)}/restore`, { key, undo_token: receipt.undo_token })
      // A later navigation is never stolen by an earlier request finishing.
      if (!ownsView()) return
      if (useStore.getState().chatConversations[key!]?.id === opened) await showConversation(previous)
      await refreshList()
    } }, 15000)
  }
  const refreshList = async () => {
    if (!key) return
    const started = performance.now()
    const r = await api.get<{ conversations: Conversation[]; deleted?: (Conversation & { undo_until: number; undo_token: string })[]; server_now?: number }>(`/chat/conversations?key=${encodeURIComponent(key)}`)
    if (!ownsView()) return
    setConversations(r.conversations)
    const s = useStore.getState(), selected = s.chatConversations[key]
    const current = r.conversations.find((c) => c.id === selected?.id)
    if (current && current.title !== selected.title) s.set({ chatConversations: { ...s.chatConversations, [key]: current } })
    if (r.server_now !== undefined) for (const c of r.deleted ?? []) offerUndo(c, { ...c, server_now: r.server_now }, started)
    return r
  }
  const showConversation = async (next: Conversation) => {
    if (!key || !ownsView()) return
    const s = useStore.getState()
    s.set({ chatConversations: { ...s.chatConversations, [key]: next } })
    s.setChat(key, [])
    setExpanded({})
    setRenaming(false)
    setProblem('')
    await loadChat(key)
  }
  const change = async (fn: () => Promise<void>) => {
    setBusy(true)
    setProblem('')
    try { await fn() } catch (e: any) { setProblem(String(e.message ?? e)) } finally { setBusy(false) }
  }
  useEffect(() => {
    if (key && open && chat?.at(-1)?.status === 'done') refreshList().catch(() => {})
  }, [key, open, chat?.at(-1)?.id, chat?.at(-1)?.status])

  useEffect(() => {
    if (!key || !open) return
    change(async () => {
      await loadChat(key)
      await refreshList()
    })
  }, [key, open, conversation?.id])
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [chat?.length, chat?.[chat.length - 1]?.steps?.length])

  const stopPending = !conversation?.read_only && !!chat?.some((t) => t.stop_pending)
  const running = stopPending || (!conversation?.read_only && !!chat?.some((t) => t.status === 'running'))
  const checkDelivery = async () => {
    if (!key || !conversation || !inputKey) return
    const pending = uncertain.current.get(inputKey)
    const recovered = await loadChat(key)
    if (!pending || !recovered || !ownsView() || useStore.getState().chatConversations[key]?.id !== conversation.id) return
    const saved = recovered.turns.find(t => t.id && !pending.previous.has(t.id) && t.question === pending.question)
    if (saved && (saved.status === 'done' || saved.status === 'running')) {
      if (text.trim() === pending.question) setText('')
      uncertain.current.delete(inputKey)
      push('Your original request was saved. Its current state is shown here; nothing was sent again.', 'info')
    } else if (!recovered.running) {
      uncertain.current.delete(inputKey) // Successful authoritative read: no outstanding delivery remains.
    } else throw Error('The original request is still starting. Check its saved state again before resending.')
  }
  // goingOn: Continue on an answer that stopped at its length limit (q: what its line says continues it)
  const send = async (q: string, goingOn = false) => {
    if (!key || !conversation || !inputKey || !q.trim() || running || busy || useStore.getState().chatLoading[key] || conversation.read_only) return
    if (uncertain.current.has(inputKey)) { await change(checkDelivery); return }
    const usesInput = !goingOn && (!text.trim() || text.trim() === q.trim())
    useStore.getState().clearLive(`chat:${key}`)
    useStore.getState().clearLive(`chat:${key}:reasoning`)
    useStore.getState().setChat(key, [...(chat ?? []), { question: q.trim(), status: 'running', steps: [] }])
    try {
      await api.post('/chat', { key, conversation: conversation?.id, message: q.trim(), ...(goingOn ? { continue: true } : {}) })
      if (usesInput) setText('')
    } catch (e: any) {
      if (!ownsView()) return
      // A lost POST response says nothing about whether the app saved or answered the request. Read the same
      // private conversation before restoring Send; otherwise a retry can prepare the same community action twice.
      const recovered = await loadChat(key).catch(() => undefined)
      if (!ownsView() || useStore.getState().chatConversations[key]?.id !== conversation.id) return
      const previous = new Set((chat ?? []).flatMap(t => t.id ? [t.id] : []))
      const saved = recovered?.turns.find(t => t.id && !previous.has(t.id) && t.question === q.trim())
      if (saved && (saved.status === 'done' || saved.status === 'running')) {
        if (usesInput) setText('')
        push(saved.status === 'done' ? 'Your answer was saved. The interrupted response has been recovered.' : 'Your request was saved and is still running. Wait here for its answer.', 'info')
        return
      }
      // The server answered that it is still answering an earlier question: that question shows as running (the read
      // above), and this one was not sent, so it stays in the box for when the answer is in.
      if (e instanceof ApiError && e.status === 409 && recovered?.running) {
        push('Orrery is still answering the previous question. Send this one once that answer is in.', 'info')
        if (usesInput) setText(q)
        return
      }
      if (!recovered || recovered.running) {
        uncertain.current.set(inputKey, { question: q.trim(), previous })
        setProblem('The connection interrupted the response. Delivery is not yet known; check the saved request before sending again.')
        return // Keep the optimistic running state until an authoritative read succeeds; never blind-resend.
      }
      push(String(e.message ?? e), 'bad')
      if (useStore.getState().chatConversations[key]?.id === conversation?.id) {
        if (!recovered) useStore.getState().setChat(key, chat ?? [])
        if (usesInput) setText(q)
      }
    }
  }
  // Stop is a request. Only the backend's terminal acknowledgement ends an unconfirmed Stop.
  const stop = async () => {
    if (!key) return
    const selected = conversation?.id
    try {
      // failed: the platform did not stop it (it may still run), so Stop can be pressed again
      const r = await api.post<{ stopped: boolean; pending?: boolean; state?: 'canceled' | 'completed' | 'failed' | 'rejected';
        task_id?: string | null; reason?: string; failed?: boolean }>('/chat/stop', { key, conversation: selected })
      if (!ownsView() || useStore.getState().chatConversations[key]?.id !== selected) return
      if (!r.stopped || r.reason) push(r.reason ?? 'nothing to stop', r.failed ? 'bad' : 'info')
      // The terminal turn is read from this same conversation even when its live update was missed.
      await loadChat(key)
    } catch (e: any) {
      if (ownsView()) push(String(e.message ?? e), 'bad')
    }
  }
  const fresh = async () => {
    if (!key || stopPending) return
    const r = await api.post<{ conversation: Conversation }>('/chat/conversations', { key })
    await showConversation(r.conversation)
    await refreshList()
  }
  const remove = async () => {
    if (!key || !conversation) return
    const previous = conversation
    const started = performance.now()
    let r: { deleted: { undo_until: number; server_now: number; undo_token: string } }
    try { r = await api.del(`/chat?key=${encodeURIComponent(key)}&conversation=${encodeURIComponent(previous.id)}`) }
    catch (e) {
      // The server may have deleted it before the response was lost. Its own receipt confirms the outcome.
      const recovered = await refreshList().catch(() => undefined)
      const deleted = recovered?.deleted?.find((c) => c.id === previous.id)
      if (!deleted || recovered?.server_now === undefined) throw e
      r = { deleted: { ...deleted, server_now: recovered.server_now } }
    }
    if (!ownsView()) return
    offerUndo(previous, r.deleted, started)
    const s = useStore.getState()
    const rest = { ...s.chatConversations }
    delete rest[key]
    s.set({ chatConversations: rest })
    s.setChat(key, [])
    await loadChat(key)
    await refreshList()
  }
  const who = useMemo(() => (kind === 'org' ? 'your organization' : "your contributions to others' needs"), [kind])

  if (!key || mode === 'race') return null
  if (!open)
    return (
      <button className="chat-fab glass strong" onClick={() => set({ chatOpen: true })} title="Talk with Orrery">
        <span className="spark">✦</span> Ask Orrery
      </button>
    )
  return (
    <div className="chat-dock glass strong fade-in">
      <div className="chat-head">
        <div>
          <div className="kicker">Orrery · {who}</div>
          <div className="muted" style={{ fontSize: 11 }}>
            Answers from {kind === 'org' ? 'your files, your analysis' : 'your files, your profile, the open needs'} and the shared records
            {platformName ? ` in ${platformName}` : ''}.
          </div>
        </div>
        <div className="row" style={{ gap: 6 }}>
          <button className="btn sm ghost" onClick={() => change(fresh)} disabled={busy || loading[key] || stopPending} title="Start a new conversation; this one stays saved">
              New
          </button>
          <button className="btn sm ghost" onClick={() => set({ chatOpen: false })} aria-label="Close the conversation" title="Close">
            ✕
          </button>
        </div>
      </div>
      <div className="chat-conversations">
        <label>Conversation <select aria-label="Conversation" value={conversation?.id ?? ''} disabled={busy}
          onChange={(e) => { const row = conversations.find((c) => c.id === e.target.value); if (row) change(() => showConversation(row)) }}>
          {!conversation && <option value="">Loading…</option>}
          {conversation && !conversations.some((c) => c.id === conversation.id) && <option value={conversation.id}>{conversation.title}</option>}
          {conversations.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
        </select></label>
        {!conversation?.read_only && conversation && <>
          <button className="btn sm ghost" disabled={busy} onClick={() => { setName(conversation.title); setRenaming(true) }}>Rename</button>
          <button className="btn sm ghost" disabled={busy || running} onClick={() => change(remove)}>Delete</button>
        </>}
        {renaming && <form onSubmit={(e) => { e.preventDefault(); change(async () => {
          const r = await api.patch<{ conversation: Conversation }>(`/chat/conversations/${conversation?.id}`, { key, title: name })
          await showConversation(r.conversation); await refreshList()
        }) }}>
          <input aria-label="Conversation name" autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn sm" disabled={busy || !name.trim()}>Save name</button>
          <button type="button" className="btn sm ghost" onClick={() => setRenaming(false)}>Cancel</button>
        </form>}
        {conversation?.read_only && <p className="muted">This earlier team conversation is read-only. New starts your own conversation and keeps this history.</p>}
        {problem && <div role="alert" className="error">{problem} <button className="btn sm ghost" onClick={() => change(async () => { await checkDelivery(); await refreshList() })}>{inputKey && uncertain.current.has(inputKey) ? 'Check saved request' : 'Try again'}</button></div>}
      </div>
      <div className="chat-body">
        {!chat?.length && (
          <div className="chat-empty">
            <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>Ask anything, for example:</div>
            {STARTERS[kind].map((q) => (
              <button key={q} className="chip-q" onClick={() => send(q)}>
                {q}
              </button>
            ))}
          </div>
        )}
        {chat?.map((t, i) => (
          <div key={t.id ?? i} className="turn">
            <div className="q">{named(t.question)}</div>
            {/* what the agent did, when it did something: never "0 lookups" over an answer that looked nothing up, or after a
                wait before the agent started */}
            {!t.stop_pending && !!t.steps?.some(listed) && (t.status === 'running' || t.steps.some((s) => listed(s) && s.kind !== 'wait')) && (
              <div className="steps">
                <button className="steps-h" onClick={() => setExpanded((x) => ({ ...x, [i]: !x[i] }))}>
                  {t.status === 'running' ? <span className="spin" /> : null}
                  {t.status === 'running' && !lookups(t.steps) ? lastStep(t.steps, platform) : count(lookups(t.steps), 'lookup')}
                  {t.status === 'running' && lookups(t.steps) ? ` · ${lastStep(t.steps, platform)}` : ''}
                  <span className="muted">{expanded[i] ? '▴' : '▾'}</span>
                </button>
                {(expanded[i] || t.status === 'running') && (
                  <div className="steps-list">
                    {t.steps.filter(listed)
                      .slice(t.status === 'running' && !expanded[i] ? -4 : 0).map((s, j) => (
                      <div key={j} className={`st st-${s.kind}`}>
                        {s.kind === 'tool' ? (
                          <>
                            <b>{stepWords(s.tool)}</b> <span className="mono">{named(s.input ?? '')}</span>
                          </>
                        ) : s.kind === 'tool_start' ? (
                          <span className="muted"><b>{stepWords(s.tool)}</b>…</span>
                        ) : s.kind === 'plan' ? (
                          <span className="muted">{s.label ? `${s.label}: ` : ''}{s.text}</span>
                        ) : s.kind === 'review' ? (
                          <span className="warn">self-check: {(s.problems ?? []).slice(0, 2).join(' · ')}</span>
                        ) : s.kind === 'wait' ? (
                          <span className="muted">
                            {s.thought}
                            {s.url && <> <a href={s.url} target="_blank" rel="noreferrer">Decide in {platform}</a></>}
                          </span>
                        ) : (
                          <span className="muted">{s.thought}</span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
            {t.status === 'running' && !t.stop_pending && !t.steps?.length && !useStore.getState().live[`chat:${key}`] && (
              <div className="muted" style={{ fontSize: 12 }}>
                <span className="spin" /> thinking…
              </div>
            )}
            {t.status === 'running' && !t.stop_pending && <LiveText k={`chat:${key}:reasoning`} label="reasoning" />}
            {/* nothing is asked of the model while the turn waits for the shared records: no "no output yet" before it is */}
            {t.status === 'running' && !t.stop_pending && !waits(t.steps ?? []) && <LiveText k={`chat:${key}`} label="thinking" waiting />}
            {orgId && searchRefusal(t) && <OptionalModelRefusal key={orgId} oid={orgId} id="document-search" line={searchRefusal(t)!} />}
            {t.status === 'error' && <div className="a err">{t.error}</div>}
            {!conversation?.read_only && ['error', 'stopped', 'not-completed'].includes(t.status) &&
              <button className="btn sm ghost" disabled={running || busy} onClick={() => send(t.question)}>Try this question again</button>}
            {(t.status === 'not-completed' || t.status === 'stopped') && (
              <div className={`a ${t.status === 'stopped' ? 'muted' : 'err'}`}>
                <b>{t.status === 'stopped' ? 'Stopped' : 'Not answered'}</b> — {t.error}
                {t.resolveInPlatform && !t.stop_pending && (
                  <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
                    {t.code === 'approval_unavailable' ? (
                      // the person makes the change in the backend after this run ended without approval
                      <>This is not an answer: the change did not happen.{' '}
                        {t.resolveAt
                          ? <><a href={t.resolveAt} target="_blank" rel="noreferrer">Open the conversation in {platform}</a> to make it there, where you are asked to approve it.</>
                          : `It is made in ${platform}, signed in for this organization, where you are asked to approve it.`}</>
                    ) : (
                      <>This is not an answer: the run waits for a decision in {platform}.{' '}
                        {t.resolveAt
                          ? <><a href={t.resolveAt} target="_blank" rel="noreferrer">Open it in {platform}</a> to approve or decline it.</>
                          : `Resolve it in ${platform}, signed in for this organization.`}</>
                    )}{' '}
                    Orrery does not approve for you or ask another model.
                  </div>
                )}
              </div>
            )}
            {t.status === 'done' && (
              <div className="a">
                <MockReply model={t.llm} />
                <Markdown text={t.answer ?? ''} />
                {t.cut && (
                  <div className="cut" role="note">
                    <span>{t.cut.notice}</span>
                    {!conversation?.read_only && i === chat.length - 1 && t.cut.continue && (
                      <button className="btn sm" disabled={running || busy} onClick={() => send(t.cut!.continue!.message, true)}>Continue</button>
                    )}
                  </div>
                )}
                {!conversation?.read_only && !!t.approvals?.length && t.id && <Approvals chatKey={key!} conversation={conversation?.id} turn={t.id} list={t.approvals} />}
                {!!t.citations?.length && (
                  <div className="cites">
                    <BasisRow list={t.citations} label="Sources" />
                  </div>
                )}
                {!!t.missing?.length && (
                  <div className="missing">
                    <b>Not known yet:</b> {t.missing.map(named).join(' · ')}
                  </div>
                )}
                <div className="meta muted">
                  {t.seconds && !isMockReply(t.llm) ? `${t.seconds}s · ` : ''}
                  {modelName(t.llm)}
                </div>
                {!conversation?.read_only && i === chat.length - 1 && !!t.suggested?.length && (
                  <div className="suggest">
                    {t.suggested.map((q) => (
                      <button key={q} className="chip-q" onClick={() => send(q)}>
                        {named(q)}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form
        className="chat-input"
        onSubmit={(e) => {
          e.preventDefault()
          send(text)
        }}
      >
        <textarea
          value={text}
          placeholder={stopPending ? 'Stop is not confirmed yet…' : running ? 'Orrery is answering…' : 'Ask Orrery…'}
          rows={2}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.nativeEvent.keyCode !== 229) {
              e.preventDefault()
              send(text)
            }
          }}
          disabled={running || busy || loading[key] || !conversation || conversation.read_only}
        />
        {running ? (
          <button type="button" className="btn sm" onClick={stop} title={`Ask ${platform} to stop this task`}>
            Stop
          </button>
        ) : (
          <button className="btn primary sm" disabled={!text.trim() || busy || loading[key] || !conversation || conversation.read_only}>
            Send
          </button>
        )}
      </form>
    </div>
  )
}

const lookups = (steps: ChatStep[]) => steps.filter((s) => s.kind === 'tool' && stepWords(s.tool)).length

// whether the turn still waits for shared records or for the person's decision in the platform
const waits = (steps: ChatStep[]) => steps.at(-1)?.kind === 'wait' && !steps.at(-1)?.over

// the steps a turn lists: what its agent did (a lookup, the backend's planning, a self-check) and a wait while it lasts;
// never what the model wrote (the answer says it), nor a wait that is over
const listed = (s: ChatStep) =>
  shownStep(s.kind, s.tool) && !['delta', 'thinking', 'final'].includes(s.kind) && !(s.kind === 'wait' && s.over)

function lastStep(steps: ChatStep[], platform: string) {
  if (waits(steps)) return steps.at(-1)?.url ? `waiting for your decision in ${platform}` : 'waiting for the shared records'
  const s = [...steps].reverse().find((x) => (x.kind === 'tool' || x.kind === 'tool_start') && stepWords(x.tool))
  if (!s) return 'thinking'
  // what it looked up, each reference by its name as in the answer (never an id such as CP:ext:pypdf)
  return `${stepWords(s.tool)}${s.kind === 'tool' && s.input ? `: ${named(s.input).slice(0, 40)}` : '…'}`
}

/** The actions the agent prepared in this answer. What reaches others opens its review in Share (the exact draft or
 *  need it is about), where it is approved; a step of a plan is approved here after its sign-off. Each can be declined
 *  here. */
function Approvals({ chatKey, conversation, turn, list }: { chatKey: string; conversation?: string; turn: string; list: Approval[] }) {
  const push = useStore((s) => s.pushToast)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  const decide = async (a: Approval, decision: 'approve' | 'decline', digest?: string) => {
    setBusy(a.id)
    try {
      const r = await api.post<Approval>('/chat/approve', {
        key: chatKey, conversation, turn, approval: a.id, decision, ...(digest ? { confirm: { digest } } : {}),
      })
      setConfirming(null)
      if (r.status === 'error') push(`Not done: ${r.result?.error ?? 'error'}`, 'bad')
      else push(decision === 'approve' ? 'Done' : 'Declined', decision === 'approve' ? 'good' : 'info')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="approvals">
      {list.map((a) => (
        <div key={a.id} className={`approval ${a.status}`}>
          <div className="ap-sum">
            {a.summary}
            {!!a.unfound && a.status === 'pending' && (
              <div className="unfound">{a.unfound} of its sources could not be found: open the draft to see which.</div>
            )}
          </div>
          {a.status === 'pending' && confirming === a.id && a.signoff ? (
            <SignOff s={a.signoff} busy={busy === a.id} onCancel={() => setConfirming(null)}
              onConfirm={(digest) => decide(a, 'approve', digest)} />
          ) : a.status === 'pending' && REVIEWED_IN_SHARE[a.action] ? (
            <span className="ap-btns">
              <button className="btn sm primary" disabled={!!busy}
                title="Opens what it would publish in Share, where you review it and approve it"
                onClick={() => openShare(REVIEWED_IN_SHARE[a.action](a.args ?? {}), { kind: 'chat', key: chatKey, conversation }, { key: chatKey, conversation, turn, approval: a })}>
                Review in Share →
              </button>
              <button className="btn sm ghost" disabled={!!busy} onClick={() => decide(a, 'decline')}>
                Decline
              </button>
            </span>
          ) : a.status === 'pending' ? (
            <span className="ap-btns">
              <button className="btn sm primary" disabled={!!busy || (a.action === 'execute_control' && !a.signoff)}
                onClick={() => (a.action === 'execute_control' ? setConfirming(a.id) : decide(a, 'approve'))}>
                {busy === a.id ? <span className="spin" /> : null} {a.action === 'execute_control' ? 'Approve…' : 'Approve'}
              </button>
              <button className="btn sm ghost" disabled={!!busy} onClick={() => decide(a, 'decline')}>
                Decline
              </button>
            </span>
          ) : (
            <span className={`ap-st ${a.status}`}>
              {a.status === 'done' ? '✓ done' : a.status === 'declined' ? 'declined' : `not done: ${a.result?.error ?? 'error'}`}
              {a.decided_by ? ` · by ${byText(a.decided_by)}` : ''}
            </span>
          )}
        </div>
      ))}
    </div>
  )
}
