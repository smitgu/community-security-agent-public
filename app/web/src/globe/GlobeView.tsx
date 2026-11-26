import { useEffect, useMemo, useRef, useState } from 'react'
import { GUARD, Globe, RISK, type FreeRect } from './Globe'
import { emphasisFor, type Emphasis } from '../emphasis'
import { buildScene } from '../scene'
import { useStore } from '../store'
import { realControls } from '../realControls'
import { pressable } from '../ui/pressable'
import type { Flow } from '../types'

let globeSingleton: Globe | null = null
export const getGlobe = () => globeSingleton

function activityOf(flows: Flow[]) {
  const act: Record<string, number> = {}
  const links = new Map<string, { src: string; dst: string; usd: number }>()
  for (const f of flows) {
    act[f.src] = (act[f.src] ?? 0) + f.usd
    if (f.dst !== f.src) act[f.dst] = (act[f.dst] ?? 0) + f.usd
    if (f.src === f.dst) continue
    const k = `${f.src}>${f.dst}`
    const l = links.get(k) ?? { src: f.src, dst: f.dst, usd: 0 }
    l.usd += f.usd
    links.set(k, l)
  }
  return { act, links: [...links.values()].sort((a, b) => b.usd - a.usd).slice(0, 160) }
}

export function GlobeView() {
  const host = useRef<HTMLDivElement>(null)
  const st = useStore()
  const { clusters, categories, items, bundle, community, verifierView, mode, layers, flows, classes, techniques } = st
  const names = useMemo(() => {
    const m: Record<string, string> = {}
    for (const c of classes) m[c.id] = c.title
    for (const t of techniques) m[t.id] = t.title
    for (const i of items) m[i.id] = i.title.split(' — ')[0]
    return m
  }, [classes, techniques, items])

  // activity is recomputed at most every few seconds to keep the scene stable
  const actKey = Math.floor(Date.now() / 4000)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const { act, links } = useMemo(() => activityOf(flows), [actKey, flows.length > 0])

  useEffect(() => {
    if (!host.current) return
    const g = new Globe(host.current)
    globeSingleton = g
    g.onSelect = (id) => {
      const s = useStore.getState()
      if (!id) return s.set({ selection: null })
      if (id.startsWith('c:')) return s.set({ selection: { kind: 'component', id: id.slice(2) } })
      if (id === 'org') return s.set({ selection: { kind: 'component', id: '__org' } })
      if (id.startsWith('mem:')) return s.set({ selection: { kind: 'member', id: id.slice(4) } })
      // the verifier hub lists the provider's modules; a module opens what it corresponds to (the scene numbers
      // the modules whose target is on the map)
      if (id === 'ver') return s.set({ selection: { kind: 'provider', id: s.verifierId } })
      if (id.startsWith('vm:')) {
        const mods = (s.verifierView?.verifier.modules ?? []).filter((m) => g.screenPosition(m.target))
        const m = mods[Number(id.slice(3))]
        return s.set({ selection: m ? { kind: 'cluster', id: m.target } : { kind: 'provider', id: s.verifierId } })
      }
      if (id.startsWith('i:')) {
        const iid = id.slice(2)
        const a = s.bundle?.triage?.assessments.find((x) => x.item_id === iid)
        return s.set({ selection: a ? { kind: 'assessment', id: a.id } : { kind: 'item', id: iid } })
      }
      if (s.clusters.some((c) => c.id === id) || id.startsWith('ext:')) {
        const cp = s.bundle?.triage?.chokepoints.find((c) => c.target === id)
        if (cp && s.mode === 'use') return s.set({ selection: { kind: 'chokepoint', id: cp.id } })
        return s.set({ selection: { kind: 'cluster', id } })
      }
      return s.set({ selection: { kind: 'item', id } })
    }
    return () => {
      g.dispose()
      globeSingleton = null
    }
  }, [])

  const scene = useMemo(
    () =>
      buildScene({
        mode,
        layers,
        categories,
        clusters,
        activity: act,
        items,
        org: bundle?.org ?? null,
        triage: bundle?.triage ?? null,
        community,
        verifier: verifierView,
        showDowngraded: false,
        names,
      }),
    [mode, layers, categories, clusters, act, items, bundle, community, verifierView, names],
  )

  useEffect(() => {
    const g = globeSingleton
    if (!g || !clusters.length) return
    g.setNodes(scene.nodes)
    g.setEdges(scene.edges)
    g.setHeat(layers.flows ? scene.heat : [])
    g.setLinks(layers.flows ? links : [], scene.colorOf)
  }, [scene, links, layers.flows, clusters.length])

  // hand new flows to the globe as moving particles
  useEffect(() => {
    const unsub = useStore.subscribe((s, prev) => {
      if (s.newFlows !== prev.newFlows && s.newFlows.length) {
        if (s.layers.flows) getGlobe()?.pushFlows(s.newFlows, 11)
        useStore.setState({ newFlows: [] })
      }
    })
    return unsub
  }, [])

  // the map follows what is being looked at: an open incident first, otherwise the selection
  const { selection, incidents, incidentOpen } = st
  // the scene is rebuilt as live activity changes; what is drawn changes only with the nodes on it
  const nodeIds = scene.nodes.map((n) => n.id).join('\n')
  const emphasis = useMemo(() => {
    const ids = new Set(nodeIds.split('\n'))
    const subject = incidentOpen ? ({ kind: 'incident', id: incidentOpen } as const) : selection
    return emphasisFor(subject, {
      has: (id) => ids.has(id),
      org: bundle?.org ?? null,
      triage: bundle?.triage ?? null,
      items,
      community,
      incidents: incidents?.items ?? [],
      controls: realControls(incidents?.controls),
    })
  }, [nodeIds, selection, incidentOpen, bundle, items, community, incidents])
  const [free, setFree] = useState<FreeRect>({ left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight })
  // folding a window away gives its room to the map: what is shown is framed again in the larger free part
  const { collapsed } = st
  useEffect(() => {
    const rect = freeRect()
    setFree(rect)
    globeSingleton?.setEmphasis(emphasis, rect)
  }, [emphasis, collapsed])

  return (
    <>
      <div className="globe-host" ref={host} />
      {emphasis && (emphasis.risk.length > 0 || emphasis.guard.length > 0) && (
        <MapKey emphasis={emphasis} centre={(free.left + free.right) / 2} onClear={() => st.set({ selection: null, incidentOpen: null })}
          onOpen={reopen(selection)} />
      )}
    </>
  )
}

/** The part of the screen the panels, the detail card, the top bar and the map key leave uncovered. A folded
 *  detail card is a bar under the top bar: it takes from the top, not from the left. */
function freeRect(): FreeRect {
  const edge = (selector: string, side: 'left' | 'top' | 'right' | 'bottom', start: number, pick: typeof Math.max) =>
    [...document.querySelectorAll(selector)].reduce((v, el) => pick(v, el.getBoundingClientRect()[side]), start)
  const r = {
    left: edge('.hud.left, .detail:not(.folded)', 'right', 0, Math.max),
    top: edge('.hud.topbar, .detail.folded', 'bottom', 0, Math.max),
    right: edge('.hud.right', 'left', window.innerWidth, Math.min),
    bottom: edge('.map-key', 'top', window.innerHeight, Math.min),
  }
  if (r.right - r.left < 240) Object.assign(r, { left: 0, right: window.innerWidth })
  if (r.bottom - r.top < 240) Object.assign(r, { top: 0, bottom: window.innerHeight })
  return r
}

/** What the map key's title brings back: an incident shown on the map reopens, a folded detail card unfolds. */
function reopen(sel: ReturnType<typeof useStore.getState>['selection']): (() => void) | null {
  const s = useStore.getState()
  if (sel?.kind === 'incident') return () => s.set({ incidentOpen: sel.id, selection: null })
  if (sel && s.collapsed.detail) return () => s.toggleCollapsed('detail')
  return null
}

/** What the red and green on the map mean, for what is shown now. */
function MapKey({ emphasis, centre, onClear, onOpen }: { emphasis: Emphasis; centre: number; onClear: () => void; onOpen: (() => void) | null }) {
  const open = emphasis.risk.some((h) => !h.known)
  return (
    <div className="map-key glass" style={{ left: centre }}>
      <div className="mk-title">
        {onOpen ? (
          <a className="ref-link" title="open it again" {...pressable(onOpen)}>
            {emphasis.title}
          </a>
        ) : (
          <span>{emphasis.title}</span>
        )}
        <button className="btn sm ghost" onClick={onClear} title="Back to the whole map">
          ✕
        </button>
      </div>
      {emphasis.risk.length > 0 && (
        <div className="mk-row">
          <i className="mk-line" style={{ background: RISK }} />
          How harm would reach the organization
        </div>
      )}
      {open && (
        <div className="mk-row">
          <i className="mk-line dashed" style={{ color: RISK }} />
          A link the analysis has not established
        </div>
      )}
      {emphasis.guard.length > 0 && (
        <div className="mk-row">
          <i className="mk-ring" style={{ borderColor: GUARD }} />
          Where a recommended countermeasure acts
        </div>
      )}
    </div>
  )
}
