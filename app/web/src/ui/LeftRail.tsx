import { useEffect, useMemo, useState } from 'react'
import { ago, fmtUsd } from '../api'
import { type Layer, useStore } from '../store'
import type { Alert, Flow } from '../types'
import { CollapseButton } from './Collapse'
import { pressable } from './pressable'
import { detectedText } from './Speed'

const LAYERS: { key: Layer; label: string; color: string }[] = [
  { key: 'flows', label: 'Live value flows', color: '#5ee7ff' },
  { key: 'threats', label: 'Threat intelligence', color: '#ff4d7a' },
  { key: 'org', label: 'Your organization', color: '#ffb547' },
  { key: 'matches', label: 'Matched risks', color: '#ff9a52' },
  { key: 'chokepoints', label: 'Chokepoints', color: '#ffd27a' },
  { key: 'community', label: 'Community members', color: '#5ef2d0' },
]

function Spark({ values }: { values: number[] }) {
  const w = 240
  const h = 34
  if (values.length < 2) return <svg className="spark" viewBox={`0 0 ${w} ${h}`} />
  const max = Math.max(...values, 1)
  const pts = values.map((v, i) => [(i / (values.length - 1)) * w, h - 3 - (Math.log10(1 + v) / Math.log10(1 + max)) * (h - 6)])
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
      <defs>
        <linearGradient id="sg" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="#5ee7ff" stopOpacity="0.35" />
          <stop offset="1" stopColor="#5ee7ff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${d} L${w},${h} L0,${h} Z`} fill="url(#sg)" />
      <path d={d} fill="none" stroke="#5ee7ff" strokeWidth="1.4" />
      <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r="2.5" fill="#bff6ff" />
    </svg>
  )
}

/** The chain's head block, how fresh it is, and the ETH price. */
function ChainHead() {
  const status = useStore((s) => s.status)
  const [, tick] = useState(0)
  useEffect(() => {
    const t = setInterval(() => tick((x) => x + 1), 1000)
    return () => clearInterval(t)
  }, [])
  const age = status?.lastBlockTime ? Math.max(0, Math.round(Date.now() / 1000 - status.lastBlockTime)) : null
  const live = status && !status.error && age !== null && age < 60
  const eth = status?.prices?.eth
  return (
    <div className="chain-head" title={status?.rpc ?? ''}>
      <span className={`dot ${live ? 'live' : status?.error ? 'bad' : 'warn'}`} />
      block <b>#{status?.head?.toLocaleString() ?? '—'}</b>
      {age !== null && <span>{age}s</span>}
      <span className="sep">·</span>
      ETH <b>${eth ? eth.toLocaleString(undefined, { maximumFractionDigits: 0 }) : '—'}</b>
      {status?.error && <div className="stale" title={status.rpc}>chain read failing: {status.error}</div>}
    </div>
  )
}

/** What an alert opens: its transaction on Etherscan, else what it is about on the map, else its block. */
function alertTarget(a: Alert): (() => void) | null {
  if (a.flow?.tx) return () => window.open(`https://etherscan.io/tx/${a.flow!.tx}`, '_blank', 'noopener')
  if (a.target) return () => useStore.getState().set({ selection: { kind: 'cluster', id: a.target! } })
  if (a.record) return () => useStore.getState().set({ selection: { kind: 'item', id: a.record! } })
  if (a.block) return () => window.open(`https://etherscan.io/block/${a.block}`, '_blank', 'noopener')
  return null
}

// the latest large flows, labelled ones first when there are enough of them
function latestFlows(flows: Flow[]) {
  const recent = flows.slice(-160)
  const labeled = recent.filter((f) => f.srcLabeled || f.dstLabeled || f.inferred || f.ioc)
  return (labeled.length >= 8 ? labeled : recent)
    .slice()
    .sort((a, b) => b.ts - a.ts || b.usd - a.usd)
    .slice(0, 10)
}

/** The latest large flows running past in one small line; the set is refreshed once per pass. */
function FlowFeed() {
  const flows = useStore((s) => s.flows)
  const clusters = useStore((s) => s.clusters)
  const names = useMemo(() => new Map(clusters.map((c) => [c.id, c.name])), [clusters])
  const [shown, setShown] = useState<Flow[]>([])
  // the first flows arrive after the page opens; after that a pass picks up the new ones
  if (!shown.length && flows.length) setShown(latestFlows(flows))
  if (!shown.length) return null
  const nm = (id: string) => (id.startsWith('cohort-') ? 'unlabeled wallet' : names.get(id) ?? id)
  const pass = (copy: number) =>
    shown.map((f) => (
      <a
        key={`${copy}:${f.id}`}
        className={`tick ${f.ioc ? 'ioc' : ''}`}
        href={`https://etherscan.io/tx/${f.tx}`}
        target="_blank"
        rel="noreferrer"
        title={`${f.amount.toLocaleString()} ${f.asset} · block ${f.block}`}
        aria-hidden={copy ? true : undefined}
        tabIndex={copy ? -1 : undefined}
      >
        <span className="amt">{fmtUsd(f.usd)}</span>
        <span className="asset">{f.asset}</span>
        <span>
          {nm(f.src)} → {nm(f.dst)}
        </span>
      </a>
    ))
  return (
    <div className="flow-feed">
      <div
        className="ff-track"
        style={{ animationDuration: `${shown.length * 4}s` }}
        onAnimationIteration={() => setShown(latestFlows(useStore.getState().flows))}
      >
        {pass(0)}
        {pass(1)}
      </div>
    </div>
  )
}

export function LeftRail() {
  const flows = useStore((s) => s.flows)
  const blocks = useStore((s) => s.blocks)
  const layers = useStore((s) => s.layers)
  const toggle = useStore((s) => s.toggleLayer)
  const categories = useStore((s) => s.categories)
  const items = useStore((s) => s.items)
  const alerts = useStore((s) => s.alerts)
  const bundle = useStore((s) => s.bundle)
  const community = useStore((s) => s.community)
  const mode = useStore((s) => s.mode)

  const stats = useMemo(() => {
    const now = Date.now() / 1000
    const recent = flows.filter((f) => now - f.ts < 900)
    const usd = recent.reduce((a, f) => a + f.usd, 0)
    const big = recent.reduce((m, f) => (f.usd > (m?.usd ?? 0) ? f : m), null as (typeof recent)[number] | null)
    const labeled = recent.filter((f) => f.srcLabeled || f.dstLabeled).length
    return { n: recent.length, usd, big, labeled, ioc: recent.filter((f) => f.ioc).length }
  }, [flows])

  const counts: Partial<Record<Layer, number>> = {
    threats: items.length,
    org: bundle?.org?.components.length,
    matches: bundle?.triage?.assessments.filter((a) => a.priority !== 'downgraded').length,
    chokepoints: bundle?.triage?.chokepoints.length,
    community: community?.members.length,
  }

  return (
    <div className="hud left">
      <div className="glass card fade-in">
        <h3 className="with-fold">
          Ethereum mainnet · last 15 min
          <CollapseButton k="rail" />
        </h3>
        <ChainHead />
        <div className="stats">
          <div className="stat">
            <div className="v">{fmtUsd(stats.usd)}</div>
            <div className="k">value in large flows</div>
          </div>
          <div className="stat">
            <div className="v">{stats.n.toLocaleString()}</div>
            <div className="k">flows ≥ $20k</div>
          </div>
          <div className="stat">
            <div className="v">{stats.big ? fmtUsd(stats.big.usd) : '—'}</div>
            <div className="k">largest{stats.big?.asset ? ` · ${stats.big.asset}` : ''}</div>
          </div>
          <div className="stat">
            <div className="v" style={{ color: stats.ioc ? 'var(--threat)' : undefined }}>{stats.ioc}</div>
            <div className="k">IoC contacts</div>
          </div>
        </div>
        <Spark values={blocks.map((b) => b.flowUsd)} />
        <FlowFeed />
      </div>

      <div className="glass card fade-in" style={{ animationDelay: '0.08s' }}>
        <h3>Layers</h3>
        <div className="layers">
          {LAYERS.filter((l) => mode === 'use' || ['flows', 'threats', 'community'].includes(l.key)).map((l) => (
            <button key={l.key} className={`toggle ${layers[l.key] ? 'on' : ''}`} style={{ ['--tc' as any]: l.color }} onClick={() => toggle(l.key)}>
              <span className="sw" />
              {l.label}
              {counts[l.key] != null && <span className="cnt">{counts[l.key]}</span>}
            </button>
          ))}
        </div>
        <div className="legend" style={{ marginTop: 10 }}>
          {Object.entries(categories)
            .filter(([k]) => k !== 'unlabeled')
            .map(([k, c]) => (
              <span key={k}>
                <i style={{ background: c.color, boxShadow: `0 0 6px ${c.color}` }} />
                {c.name}
              </span>
            ))}
        </div>
      </div>

      {alerts.length > 0 && (
        <div className="glass card fade-in" style={{ animationDelay: '0.16s', minHeight: 0, overflow: 'hidden' }}>
          <h3>
            <span className="dot bad live" /> Live alerts
          </h3>
          <div className="alerts">
            {alerts
              .slice()
              .reverse()
              .slice(0, 12)
              .map((a, i) => (
                <div className="alert" key={i} title={a.flow?.tx ? 'opens the transaction on Etherscan' : undefined} {...pressable(alertTarget(a))}>
                  <span className="t">{ago(a.ts)}</span>
                  <span style={{ color: a.severity === 'high' || a.severity === 'critical' ? '#ffb3c6' : undefined }}>
                    {a.title}
                    {detectedText(a.timing) && <span className="detected block">⏱ {detectedText(a.timing)}</span>}
                  </span>
                </div>
              ))}
          </div>
        </div>
      )}
    </div>
  )
}
