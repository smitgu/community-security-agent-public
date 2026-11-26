import { useEffect, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { SOURCE } from '../acting'
import { allowedModel, inUse, modelName, providerName } from '../modelNames'
import type { InstallationStatus } from '../types'
import { TrialStatusRows } from './TrialInstallation'

type Catalog = InstallationStatus & {
  // the model the person's calls use where they act now, and who decided it (``source``)
  current: { provider?: string; model?: string; name?: string | null; source?: string; pinned: boolean; note?: string | null }
  // the organization's allowed models (null: it restricts none)
  allowed: string[] | null
  // the models offered, by provider, as ids; ``models``: each model and provider by its display name
  providers: Record<string, { models: string[] }>
  models: { names: Record<string, string>; providers: Record<string, string> }
  // the person configuring models also sees each model's ID
  configures: boolean
  ready?: boolean
  problem?: string | null
  checks: Record<string, { ok: boolean; seconds: number; error?: string | null; at: string }>
}

/** The person chooses from the models their backend offers where they act
 *  (within the organization's allowed list). Choosing one tries it once, as them; a model that does not answer is
 *  refused and the current one stays. Orrery keeps no model of its own. Each model and provider reads by its name; whoever
 *  configures models also reads each model's id. */
export function ModelPicker({ onClose }: { onClose: () => void }) {
  const set = useStore((s) => s.set)
  const push = useStore((s) => s.pushToast)
  const auth = useStore((s) => s.auth)
  const installedPlatform = useStore((s) => s.installation?.platform?.name)
  const [cat, setCat] = useState<Catalog | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [trying, setTrying] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)

  const load = () =>
    api
      .get<Catalog>('/models')
      .then((c) => {
        setCat(c)
        setOpen((o) => o ?? c.current.provider ?? Object.keys(c.providers)[0] ?? null)
      })
      .catch((e) => setErr(String(e.message ?? e)))
  useEffect(() => {
    load()
  }, [])

  const choose = async (provider: string, model: string) => {
    setTrying(`${provider}:${model}`)
    try {
      const { current, check } = await api.put<{ current: Catalog['current']; check: Catalog['checks'][string] }>('/models', { provider, model })
      setCat((previous) => previous && { ...previous, current, ready: check.ok, problem: check.error,
        checks: { ...previous.checks, [`${provider}:${model}`]: check } })
      const sys = useStore.getState().platformHealth
      if (sys) set({ platformHealth: { ...sys, agent: { ...sys.agent, ...current, ready: check.ok, problem: check.error ?? undefined } } })
      push(`Your model: ${inUse({ provider, model }, cat?.models)}`, 'good')
    } catch (e: any) {
      push(String(e.message ?? e).slice(0, 220), 'bad')
      await load()
    } finally {
      setTrying(null)
    }
  }
  const where = auth?.org ? `for ${auth.orgName ?? auth.org}` : 'for no organization'
  const source = cat?.current.source ? SOURCE[cat.current.source.split(':')[0]] ?? cat.current.source : null
  const trial = cat?.trial
  const platform = cat?.platform?.name ?? auth?.platform?.name ?? installedPlatform

  return (
    <div className="model-pop glass strong fade-in" onClick={(e) => e.stopPropagation()}>
      <div className="mp-head">
        <div>
          <div className="kicker">{trial ? 'Local trial models' : platform ? `Your model · from ${platform}` : 'Your model'}</div>
          <div className="muted" style={{ fontSize: 11.5 }}>
            {trial ? 'These choices apply to work you start in this local trial.' :
              `Your model${platform ? ` in ${platform}` : ''} applies ${where}. A head-to-head run uses its starter's model for both sides.`}
          </div>
        </div>
        <button className="btn sm ghost" onClick={onClose}>
          ✕
        </button>
      </div>
      {err && <div className="mp-err">{err}</div>}
      {!cat && !err && <div className="muted" style={{ padding: 12 }}>Reading the model list…</div>}
      {cat && (
        <>
          {(trial || cat.platform) && (
            <section className={trial ? 'mp-note trial-status-note' : 'mp-note'} aria-label="This installation">
              <div className="kicker">This installation</div>
              {trial ? <TrialStatusRows status={trial.status} /> : platform}
            </section>
          )}
          {cat.current.pinned && <div className="mp-note">{trial ? 'This trial has a fixed model choice.' :
            "Orrery's operator set the model every call uses."}</div>}
          {source && !(trial && cat.current.pinned) && <div className="mp-note">In use: {inUse(cat.current, cat.models) || 'not said'} · {source}{cat.current.note ? ` · ${cat.current.note}` : ''}</div>}
          {cat.ready === false && <div className="mp-err">Your agent cannot answer: {cat.problem}</div>}
          {cat.allowed && (
            <div className="mp-note">
              {auth?.orgName ?? auth?.org} allows {cat.allowed.map((x) => allowedModel(x, cat.models.names, cat.models.providers)).join(', ')
              || 'no model'}. Its administrators set this in {platform ? `${platform}'s` : 'the'} Organization panel.
            </div>
          )}
          <div className="mp-list">
            {Object.entries(cat.providers).map(([prov, p]) => (
              <div key={prov} className={`mp-prov ${open === prov ? 'open' : ''}`}>
                <button className="mp-prov-h" onClick={() => setOpen(open === prov ? null : prov)}>
                  <span>{providerName(prov, cat.models.providers)}</span>
                  <span className="muted">{p.models.length}</span>
                </button>
                {open === prov &&
                  p.models.map((m) => {
                    const key = `${prov}:${m}`
                    const cur = cat.current.provider === prov && cat.current.model === m
                    const chk = cat.checks[key]
                    return (
                      <button
                        key={m}
                        className={`mp-model ${cur ? 'on' : ''} ${chk && !chk.ok ? 'bad' : ''}`}
                        disabled={cur || !!trying || cat.current.pinned}
                        onClick={() => choose(prov, m)}
                        title={chk?.error ?? (chk?.ok ? `answered in ${chk.seconds}s` : 'not tried yet')}
                      >
                        <span className="mp-name">{modelName(key, cat.models.names)}{cat.configures && <small className="mono">{key}</small>}</span>
                        <span className="mp-tags">
                          {cur && <span className="tag on">in use</span>}
                          {trying === key && <span className="spin" />}
                          {chk && !cur && trying !== key && (
                            <span className={`tag ${chk.ok ? 'ok' : 'bad'}`}>{chk.ok ? `${chk.seconds}s` : 'unavailable'}</span>
                          )}
                        </span>
                      </button>
                    )
                  })}
              </div>
            ))}
            {!Object.keys(cat.providers).length && <div className="muted" style={{ padding: 12 }}>You have no model choices here.</div>}
          </div>
        </>
      )}
    </div>
  )
}
