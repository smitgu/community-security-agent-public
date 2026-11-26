import { useEffect, useState } from 'react'
import { api } from '../api'

export type OptionalModel = {
  id: string
  name: string
  state: 'not_added' | 'adding' | 'added' | 'update' | 'failed'
  offer: 'here' | 'settings'
  can_add: boolean
  what: string
  note?: string | null
  used_by?: string
  line?: string | null
  elsewhere?: string
  problem?: string
  requires?: { name: string; line: string; url?: string }
  progress?: { done?: number; total?: number; said?: string }
  settings_url?: string
}

const orreryModels = new Set(['name-detection', 'document-search'])
const states = {
  not_added: 'Not added',
  adding: 'Adding',
  added: 'Added',
  update: 'Update available',
  failed: 'Failed',
}

function optionalModelPath(oid: string, id: string) {
  return `/orgs/${encodeURIComponent(oid)}/optional-models/${encodeURIComponent(id)}`
}

function OptionalModelRow({ oid, initial, settingsUrl, onSettled, refusal }: {
  oid: string
  initial: OptionalModel
  settingsUrl?: string
  onSettled?: () => void
  refusal?: string
}) {
  const [model, setModel] = useState(initial)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const path = optionalModelPath(oid, model.id)
  const adding = model.state === 'adding'
  useEffect(() => setModel(initial), [initial])
  useEffect(() => {
    if (!adding) return
    let active = true
    let timer: number
    const poll = async () => {
      try {
        const update = await api.get<OptionalModel>(path)
        if (!active) return
        setError('')
        setModel(update)
        if (update.state !== 'adding') {
          onSettled?.()
          return
        }
      } catch (e) {
        if (!active) return
        setError(String(e instanceof Error ? e.message : e))
      }
      timer = window.setTimeout(poll, 1500)
    }
    timer = window.setTimeout(poll, 1500)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [adding, path, onSettled])
  const add = async () => {
    setError('')
    setSending(true)
    try {
      const update = await api.post<OptionalModel>(path)
      setModel(update)
      if (update.state !== 'adding') onSettled?.()
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
    } finally {
      setSending(false)
    }
  }
  const href = model.settings_url || settingsUrl
  const action = model.can_add && !adding && model.state !== 'added'
  const useSettings = model.offer === 'settings' || !!model.requires
  const name = model.name.toLowerCase()
  const buttonLabel = model.state === 'failed' ? `Try adding ${name} again`
    : model.state === 'update' ? `Update ${name}` : `Add ${name}`
  const said = refusal || model.problem || model.line || (action ? null : model.elsewhere)
  const total = model.progress?.total || undefined
  return <div className="optional-model" style={{ fontSize: 11, marginTop: 4 }}>
    {!refusal && <>
      <div>{model.name} <b>{states[model.state]}</b></div>
      <div className="muted">{model.what}</div>
      {model.note && <div className="muted">{model.note}</div>}
      {model.used_by && <div className="muted">{model.used_by}</div>}
    </>}
    {said && <div className={model.state === 'failed' ? 'mp-err' : 'muted'}>{said}</div>}
    {adding && <div>
      <progress className="install-progress" aria-label={model.name + ' download'} max={total}
                value={total ? model.progress?.done : undefined} />
      {model.progress?.said && <div className="muted">{model.progress.said}</div>}
    </div>}
    {action && useSettings && href && <a href={href} target="_blank" rel="noreferrer">Open Optional models</a>}
    {action && !useSettings && <button className="btn sm" disabled={sending} onClick={add}>{buttonLabel}</button>}
    {error && <div className="mp-err" role="alert">{error}</div>}
  </div>
}

export function OptionalModels({ oid, models, pages, onSettled }: {
  oid: string
  models?: OptionalModel[]
  pages?: Record<string, string>
  onSettled?: () => void
}) {
  return (models ?? []).filter(model => orreryModels.has(model.id)).map(model =>
    <OptionalModelRow key={oid + ':' + model.id} oid={oid} initial={model}
                      settingsUrl={pages?.[model.id]} onSettled={onSettled} />)
}

export function OptionalModelRefusal({ oid, id, line }: { oid: string; id: string; line: string }) {
  const [model, setModel] = useState<OptionalModel | null>(null)
  useEffect(() => {
    let active = true
    api.get<OptionalModel>(optionalModelPath(oid, id)).then(value => {
      if (active) setModel(value)
    }).catch(() => { /* The refusal remains readable when the model state cannot be fetched. */ })
    return () => { active = false }
  }, [oid, id])
  return <div role="note" className="cut">
    {model ? <OptionalModelRow oid={oid} initial={model} refusal={line} /> : <div>{line}</div>}
  </div>
}
