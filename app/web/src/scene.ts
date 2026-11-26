import * as THREE from 'three'
import type { GEdge, GNode } from './globe/Globe'
import type { Layer, Mode } from './store'
import { priorityColor } from './store'
import { count } from './count'
import type { Category, Cluster, Community, ItemBrief, OrgContext, Support, Triage, VerifierView } from './types'

const ORG = '#ffb547'
const THREAT = '#ff4d7a'
const CHOKE = '#ffd27a'
const COMMUNITY = '#5ef2d0'

function hash(s: string) {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619)
  return (h >>> 0) / 4294967295
}

function tangentOffset(dir: THREE.Vector3, seed: string, amount: number) {
  const up = Math.abs(dir.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0)
  const u = new THREE.Vector3().crossVectors(dir, up).normalize()
  const v = new THREE.Vector3().crossVectors(dir, u).normalize()
  const a = hash(seed) * Math.PI * 2
  const r = amount * (0.35 + 0.65 * hash(seed + 'r'))
  return dir.clone().add(u.multiplyScalar(Math.cos(a) * r)).add(v.multiplyScalar(Math.sin(a) * r)).normalize()
}

const v3 = (p: [number, number, number]) => new THREE.Vector3(...p)
const arr = (v: THREE.Vector3): [number, number, number] => [v.x, v.y, v.z]

// approximate region for incidents that name no entity on the globe
function regionFor(it: ItemBrief): string {
  const s = it.stats || {}
  if (s.bridge) return 'bridge'
  if (s.targetType === 'CEX') return 'cex'
  if (s.targetType === 'Wallet') return 'infra'
  if (s.classification === 'Frontend & Infrastructure') return 'infra'
  if (s.classification === 'Oracle Manipulation' || s.classification === 'Token & Share Accounting') return 'lending'
  if (s.classification === 'Key Compromise') return 'cex'
  if (s.classification === 'Rugpull') return 'unlabeled'
  if (s.classification === 'Bridge & Cross-Chain') return 'bridge'
  return 'dex'
}

interface SceneInput {
  mode: Mode
  layers: Record<Layer, boolean>
  categories: Record<string, Category>
  clusters: Cluster[]
  activity: Record<string, number>
  items: ItemBrief[]
  org: OrgContext | null
  triage: Triage | null
  community: Community | null
  verifier: VerifierView | null
  showDowngraded: boolean
  names: Record<string, string> // item id -> short display name
}

/** How a dependency is known: parsed or verified, a quote naming both sides, or only inferred. */
export const supportOf = (d: { support?: Support; origin: string }): Support =>
  d.support ?? (d.origin === 'mechanical' ? 'parsed' : d.origin === 'quoted' ? 'supported' : 'inferred')

const clip = (t: string, n = 34) => (t.length > n ? t.slice(0, n - 1).trimEnd() + '…' : t)

export interface Scene {
  nodes: GNode[]
  edges: GEdge[]
  heat: { id: string; value: number }[]
  colorOf: (id: string) => string
}

export function buildScene(s: SceneInput): Scene {
  const nodes: GNode[] = []
  const edges: GEdge[] = []
  const pos = new Map<string, THREE.Vector3>()
  const color = new Map<string, string>()
  const maxAct = Math.max(1, ...Object.values(s.activity))
  const catCentre = new Map<string, THREE.Vector3>()

  // ---------------------------------------------------------------- clusters
  for (const c of s.clusters) {
    const cat = s.categories[c.category]
    const p = v3(c.position)
    if (c.layer === 'chain') p.multiplyScalar(1.015)
    pos.set(c.id, p)
    color.set(c.id, cat?.color ?? '#9fb3d9')
    const cc = catCentre.get(c.category) ?? new THREE.Vector3()
    catCentre.set(c.category, cc.add(v3(c.position)))
    const act = s.activity[c.id] ?? 0
    const a = Math.sqrt(Math.log10(1 + act) / Math.log10(1 + maxAct))
    const unl = c.category === 'unlabeled'
    nodes.push({
      id: c.id,
      kind: 'cluster',
      label: c.name,
      sublabel: act ? `$${(act / 1e6).toFixed(1)}M /15m` : undefined,
      color: cat?.color ?? '#9fb3d9',
      position: arr(p),
      size: (c.layer === 'orbit' ? 7 : unl ? 6 : 8) + a * 11,
      alpha: unl ? 0.55 : 1,
      pulse: 0,
      labelPriority: unl ? 1 : c.layer === 'orbit' ? 3 : 4 + a * 5,
    })
  }
  for (const [k, v] of catCentre) catCentre.set(k, v.normalize())

  // ------------------------------------------------------------------ threats
  const itemNode = new Map<string, string>()
  if (s.layers.threats) {
    for (const it of s.items) {
      let dir: THREE.Vector3 | null = null
      const tg = it.targets.filter((t) => pos.has(t))
      if (tg.length) {
        dir = tg.reduce((acc, t) => acc.add(pos.get(t)!.clone().normalize()), new THREE.Vector3()).normalize()
      } else if (it.kind === 'incident') {
        dir = catCentre.get(regionFor(it)) ?? null
      }
      if (!dir) continue
      const radius = it.kind === 'actor' ? 1.55 : it.kind === 'ioc' ? 1.22 : 1.14 + hash(it.id) * 0.12
      const d = tangentOffset(dir, it.id, it.kind === 'actor' ? 0.05 : 0.2)
      const p = d.multiplyScalar(radius)
      pos.set(it.id, p)
      const loss = it.lossUsd ?? 0
      const size = it.kind === 'actor' ? 15 : it.kind === 'ioc' ? 9 : 4 + Math.max(0, Math.log10(1 + loss / 1e5)) * 2.6
      const col = it.kind === 'finding' ? COMMUNITY : it.kind === 'report' ? '#ff8fd0' : THREAT
      color.set(it.id, col)
      nodes.push({
        id: it.id,
        kind: it.kind === 'actor' ? 'actor' : it.kind === 'ioc' ? 'ioc' : 'threat',
        label: clip(it.kind === 'incident' ? it.title.split(' — ')[0] : it.title.split(':')[0], 30),
        sublabel: it.lossUsd ? `$${(it.lossUsd / 1e6).toFixed(0)}M · ${it.date ?? ''}` : it.date ?? undefined,
        color: col,
        position: arr(p),
        size,
        alpha: 0.85,
        labelPriority: it.kind === 'actor' ? 6 : loss > 2e8 ? 3 : 0.5,
      })
      itemNode.set(it.id, it.id)
      for (const t of tg) {
        edges.push({ id: `t:${it.id}:${t}`, from: it.id, to: t, color: col, style: 'dotted', opacity: 0.35, lift: 0.02 })
      }
      if (it.kind === 'actor') {
        for (const r of it.related) {
          if (pos.has(r) || s.items.some((x) => x.id === r)) edges.push({ id: `a:${it.id}:${r}`, from: it.id, to: r, color: THREAT, style: 'dashed', opacity: 0.55, lift: 0.05 })
        }
      }
    }
  }

  // ------------------------------------------------------------- organization
  const org = s.org && Array.isArray(s.org.components) ? s.org : null
  const tri = s.triage
  const compPos = new Map<string, THREE.Vector3>()
  if (org && s.layers.org && s.mode === 'use') {
    const deps = org.components.flatMap((c) => c.depends_on).filter((t) => pos.has(t))
    const hubDir = (deps.length
      ? deps.reduce((acc, t) => acc.add(pos.get(t)!.clone().normalize()), new THREE.Vector3())
      : new THREE.Vector3(0, 0.3, 1)
    ).normalize()
    const hub = hubDir.clone().multiplyScalar(1.72)
    pos.set('org', hub)
    color.set('org', ORG)
    nodes.push({ id: 'org', kind: 'org', label: org.name, sublabel: count(org.components.length, 'component'), color: ORG, position: arr(hub), size: 22, pulse: 0.4, labelPriority: 9 })
    const up = Math.abs(hubDir.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0)
    const u = new THREE.Vector3().crossVectors(hubDir, up).normalize()
    const w = new THREE.Vector3().crossVectors(hubDir, u).normalize()
    const n = org.components.length
    org.components.forEach((c, i) => {
      const ang = (i / n) * Math.PI * 2 + 0.4
      const ring = 0.3 + 0.07 * (i % 2)
      const p = hubDir
        .clone()
        .multiplyScalar(1.62)
        .add(u.clone().multiplyScalar(Math.cos(ang) * ring))
        .add(w.clone().multiplyScalar(Math.sin(ang) * ring))
      compPos.set(c.id, p)
      pos.set(`c:${c.id}`, p)
      color.set(`c:${c.id}`, ORG)
      const val = c.value_at_risk_usd ?? 0
      nodes.push({
        id: `c:${c.id}`,
        kind: 'component',
        label: c.name,
        sublabel: c.exposure !== 'unknown' ? c.exposure : undefined,
        color: '#ffd08a',
        position: arr(p),
        size: 9 + Math.min(8, Math.log10(1 + val / 1e4) * 2.2),
        labelPriority: 7,
      })
      edges.push({ id: `h:${c.id}`, from: 'org', to: `c:${c.id}`, color: ORG, style: 'solid', opacity: 0.5, lift: 0 })
    })
    // off-chain services outside the catalog (a vendor API, an RPC provider not listed) still get a
    // node of their own, further out beside the organization, so every relation the agent found is drawn
    const outside = [...new Set(org.dependencies.filter((d) => !pos.has(d.target) && compPos.has(d.component)).map((d) => d.target))]
    for (const t of outside) {
      const p = tangentOffset(hubDir, t, 0.55).multiplyScalar(2.12)
      pos.set(t, p)
      color.set(t, '#9fb3cc')
      const name = t.replace(/^ext:/, '').replace(/[-_]+/g, ' ')
      nodes.push({ id: t, kind: 'cluster', label: name.charAt(0).toUpperCase() + name.slice(1), sublabel: 'off-chain · outside the catalog',
        color: '#9fb3cc', position: arr(p), size: 10, alpha: 0.9, labelPriority: 6 })
    }
    for (const d of org.dependencies) {
      if (!pos.has(d.target) || !compPos.has(d.component)) continue
      // how the link is known: parsed/verified solid, a quote naming both sides dashed, otherwise faint dots
      const sup = supportOf(d)
      const weak = sup === 'unsupported' || sup === 'inferred'
      const style = sup === 'parsed' || sup === 'verified' ? 'solid' : sup === 'supported' ? 'dashed' : 'dotted'
      edges.push({ id: `d:${d.component}:${d.target}`, from: `c:${d.component}`, to: d.target, color: weak ? '#9a7a4a' : ORG, style, opacity: weak ? 0.18 : 0.45, lift: 0.1 })
    }
  }

  // ------------------------------------------------------------------ matches
  if (tri && org && s.layers.matches && s.mode === 'use') {
    const shown = tri.assessments.filter((a) => (s.showDowngraded ? true : a.priority !== 'downgraded') && a.priority !== 'watch')
    for (const a of shown.slice(0, 40)) {
      const cpos = compPos.get(a.component_id)
      if (!cpos) continue
      let nid = itemNode.get(a.item_id)
      if (!nid) {
        nid = `i:${a.item_id}`
        if (!pos.has(nid)) {
          // place the matched item just outside its component, fanned out
          const out = cpos.clone().normalize()
          const dir = tangentOffset(out, a.item_id, 0.42)
          const p = dir.multiplyScalar(2.0 + hash(a.item_id) * 0.18)
          pos.set(nid, p)
          const col = a.priority === 'downgraded' ? priorityColor.downgraded : THREAT
          nodes.push({
            id: nid,
            kind: a.item_id.startsWith('ADT') ? 'technique' : 'threat',
            label: clip(a.item_id.startsWith('ADT') ? `${a.item_id} ${s.names[a.item_id] ?? ''}` : s.names[a.item_id] ?? a.item_id, 30),
            sublabel: a.item_id.startsWith('INC:') ? 'incident class' : a.item_id.startsWith('ADT') ? 'MITRE AADAPT' : 'advisory',
            color: col,
            position: arr(p),
            size: 8 + a.user_need * 8,
            pulse: a.priority === 'P1' ? 1 : 0,
            labelPriority: a.priority === 'P1' ? 8 : 5,
            ring: a.priority === 'P1' ? 'priority' : null,
          })
        }
      }
      // the same failure pattern seen in real incidents, and who was behind them
      if (a.item_id.startsWith('INC:') && s.layers.threats) {
        const seen = s.items
          .filter((x) => x.kind === 'incident' && x.related.includes(a.item_id) && pos.has(x.id))
          .sort((x, y) => (y.lossUsd ?? 0) - (x.lossUsd ?? 0))
          .slice(0, 3)
        for (const inc of seen) {
          edges.push({ id: `e:${a.id}:${inc.id}`, from: nid, to: inc.id, color: THREAT, style: 'dotted', opacity: 0.5, lift: 0.18 })
          const n = nodes.find((x) => x.id === inc.id)
          if (n) n.labelPriority = Math.max(n.labelPriority ?? 0, 6)
        }
      }
      edges.push({
        id: `m:${a.id}`,
        from: nid,
        to: `c:${a.component_id}`,
        color: priorityColor[a.priority],
        style: a.applicability === 'confirmed' ? 'solid' : a.applicability === 'assumed' ? 'dashed' : 'dotted',
        opacity: a.priority === 'downgraded' ? 0.3 : 0.4 + a.user_need * 0.5,
        lift: 0.12,
      })
    }
  }

  // -------------------------------------------------------------- chokepoints
  if (tri && s.layers.chokepoints && s.mode === 'use') {
    for (const cp of tri.chokepoints) {
      const n = nodes.find((x) => x.id === cp.target)
      if (n) {
        n.ring = 'chokepoint'
        n.labelPriority = 9
        n.sublabel = cp.verified_by.some((v) => v.verified) ? 'counted by the community' : 'chokepoint'
      } else if (cp.target.startsWith('ext:')) {
        const comp = org?.dependencies.find((d) => d.target === cp.target)?.component
        const base = comp ? compPos.get(comp) : null
        if (base) {
          const p = tangentOffset(base.clone().normalize(), cp.target, 0.35).multiplyScalar(1.68)
          pos.set(cp.target, p)
          nodes.push({ id: cp.target, kind: 'cluster', label: cp.title.split(' — ')[0], sublabel: 'external · chokepoint', color: CHOKE, position: arr(p), size: 12, ring: 'chokepoint', labelPriority: 9 })
        }
      }
    }
  }

  // ---------------------------------------------------------------- community
  const showCommunity = s.mode === 'share' || s.layers.community
  if (s.community && showCommunity) {
    const members = s.community.members
    members.forEach((m, i) => {
      const deps = m.depends_on.filter((t) => pos.has(t))
      const anchor = deps.length ? deps : (m.interests ?? []).filter((t) => pos.has(t))
      const dir = (anchor.length ? anchor.reduce((acc, t) => acc.add(pos.get(t)!.clone().normalize()), new THREE.Vector3()) : new THREE.Vector3(Math.cos(i), 0.2, Math.sin(i))).normalize()
      const p = tangentOffset(dir, m.id, 0.25).multiplyScalar(2.05)
      const id = `mem:${m.id}`
      pos.set(id, p)
      const sup = m.role === 'supervisor'
      nodes.push({ id, kind: 'member', label: clip(m.name), sublabel: sup ? 'supervisor (sample)' : m.sample ? 'sample institution' : m.kind,
        color: sup ? '#c9b6ff' : COMMUNITY, position: arr(p), size: sup ? 14 : 12, alpha: 0.9, labelPriority: 5 })
      for (const t of deps) edges.push({ id: `mm:${m.id}:${t}`, from: id, to: t, color: COMMUNITY, style: 'dotted', opacity: 0.28, lift: 0.05 })
      for (const t of (m.interests ?? []).filter((x) => pos.has(x)))
        edges.push({ id: `mi:${m.id}:${t}`, from: id, to: t, color: '#c9b6ff', style: 'dotted', opacity: 0.22, lift: 0.08 })
    })
    for (const r of s.community.needs) {
      if (r.status === 'answered') continue
      const n = nodes.find((x) => x.id === r.target)
      if (!n) continue
      const inst = r.requesters.filter((d) => d.role === 'institution').length
      const sup = r.requesters.filter((d) => d.role === 'supervisor').length
      if (s.mode === 'share') {
        n.ring = n.ring ?? 'focus'
        n.sublabel = `needed by ${inst} inst${sup ? ` · ${sup} sup` : ''}`
        n.labelPriority = 8
      }
    }
  }
  if (s.verifier && s.mode === 'share') {
    // the verifier and what it maintains or operates, each linked to the entity it corresponds to
    const mods = s.verifier.verifier.modules.filter((m) => pos.has(m.target))
    if (mods.length) {
      const dir = mods.reduce((acc, m) => acc.add(pos.get(m.target)!.clone().normalize()), new THREE.Vector3()).normalize()
      const hub = tangentOffset(dir, 'verifier-hub', 0.35).multiplyScalar(1.78)
      const VER = '#7cf7ff'
      nodes.push({ id: 'ver', kind: 'module', label: s.verifier.verifier.name, sublabel: `${mods.length} modules & services`,
        color: VER, position: arr(hub), size: 20, pulse: 0.4, labelPriority: 9 })
      const hd = hub.clone().normalize()
      const up = Math.abs(hd.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0)
      const u = new THREE.Vector3().crossVectors(hd, up).normalize()
      const w = new THREE.Vector3().crossVectors(hd, u).normalize()
      mods.forEach((m, i) => {
        const ang = (i / mods.length) * Math.PI * 2 + 0.9
        const p = hd.clone().multiplyScalar(1.68).add(u.clone().multiplyScalar(Math.cos(ang) * 0.3)).add(w.clone().multiplyScalar(Math.sin(ang) * 0.3))
        const id = `vm:${i}`
        nodes.push({ id, kind: 'module', label: m.name, sublabel: (m as any).from_workspace ? 'from your workspace' : 'declared',
          color: '#b9fbff', position: arr(p), size: 9, labelPriority: 7 })
        edges.push({ id: `vh:${i}`, from: 'ver', to: id, color: VER, style: 'solid', opacity: 0.5, lift: 0 })
        edges.push({ id: `vt:${i}`, from: id, to: m.target, color: VER, style: (m as any).from_workspace ? 'solid' : 'dashed', opacity: 0.55, lift: 0.1 })
      })
    }
    for (const u of s.verifier.usage) {
      const n = nodes.find((x) => x.id === u.module.target)
      if (n) {
        n.pulse = 0.7
        n.size += 6
        n.color = '#7cf7ff'
        n.labelPriority = 10
      }
    }
  }

  // once an organization is on the map, what relates to it leads and the rest recedes
  if (org && s.mode === 'use' && s.layers.org) {
    const related = new Set<string>(['org', ...org.components.map((c) => `c:${c.id}`), ...org.components.flatMap((c) => c.depends_on)])
    for (const e of edges) {
      if (e.id.startsWith('m:') || e.id.startsWith('e:') || e.id.startsWith('d:')) {
        related.add(e.from)
        related.add(e.to)
      }
    }
    for (const n of nodes) {
      if (related.has(n.id) || n.ring) continue
      if (n.kind === 'cluster') {
        n.labelPriority = Math.min(n.labelPriority ?? 0, 1.5)
        n.alpha = (n.alpha ?? 1) * 0.7
      } else if (n.kind === 'threat' || n.kind === 'ioc') {
        n.labelPriority = 0
        n.alpha = (n.alpha ?? 1) * 0.45
      }
    }
    for (const e of edges) {
      if (e.id.startsWith('t:') && !(related.has(e.from) && related.has(e.to))) e.opacity *= 0.35
    }
  }

  const heat = s.clusters
    .filter((c) => c.layer === 'chain')
    .map((c) => ({ id: c.id, value: Math.min(1.4, Math.sqrt(Math.log10(1 + (s.activity[c.id] ?? 0)) / Math.log10(1 + maxAct)) * 1.2) }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 48)
  return { nodes, edges, heat, colorOf: (id) => color.get(id) ?? '#9fb3d9' }
}
