import { supportOf } from './scene'
import type { Selection } from './store'
import type { Assessment, Chokepoint, Community, ItemBrief, OrgContext, Support, Triage } from './types'
import type { Control, Incident } from './ui/Incidents'

/** One step along which harm would travel; `known` is false where the analysis has not established it. */
export interface Hop {
  from: string
  to: string
  known: boolean
}

/** Where a recommended countermeasure (or a check by someone else) acts; `to` draws it along a link. */
export interface Guard {
  at: string
  label: string
  to?: string
}

/** What the map shows for the thing being looked at. Every hop and guard is a relation recorded in the
 *  data (an incident naming its pattern, a dependency, an assessment, a planned control), never guessed. */
export interface Emphasis {
  title: string
  subject: string | null
  risk: Hop[]
  guard: Guard[]
  nodes: string[]
  /** Where the harm lands (the subject, what it reaches, the organization): what the camera frames.
   *  A path may start far across the globe; it then runs in from outside the view. */
  focus: string[]
}

export interface EmphasisData {
  has: (id: string) => boolean
  org: OrgContext | null
  triage: Triage | null
  items: ItemBrief[]
  community: Community | null
  incidents: Incident[]
  controls: Control[]
}

const comp = (id: string) => `c:${id}`
const established = (d?: { support?: Support; origin: string }) => !!d && ['parsed', 'verified'].includes(supportOf(d))
const PRIORITY: Assessment['priority'][] = ['P1', 'P2', 'P3']

class Builder {
  risk: Hop[] = []
  guard: Guard[] = []
  readonly d: EmphasisData
  constructor(d: EmphasisData) {
    this.d = d
  }

  hop(from: string | null, to: string | null, known: boolean) {
    if (!from || !to || from === to) return
    const same = this.risk.find((h) => h.from === from && h.to === to)
    if (same) same.known ||= known
    else this.risk.push({ from, to, known })
  }

  protect(at: string | null, label: string, to?: string) {
    if (at && !this.guard.some((g) => g.at === at && g.label === label)) this.guard.push({ at, label, to })
  }

  /** The node an item is drawn as: its own on the globe, or the matched-item node beside its component. */
  item(id: string): string | null {
    return this.d.has(id) ? id : this.d.has(`i:${id}`) ? `i:${id}` : null
  }

  /** The organization's components that depend on this target. */
  reached(target: string | undefined): string[] {
    return this.d.org?.dependencies.filter((x) => x.target === target).map((x) => comp(x.component)) ?? []
  }

  depends(component: string, target: string) {
    return this.d.org?.dependencies.find((x) => x.component === component && x.target === target)
  }

  /** Incidents that showed this pattern, and the actors behind them (the scene draws the same three). */
  precedents(itemId: string, node: string | null) {
    const seen = this.d.items
      .filter((x) => x.kind === 'incident' && x.related.includes(itemId))
      .sort((x, y) => (y.lossUsd ?? 0) - (x.lossUsd ?? 0))
      .slice(0, 3)
    for (const inc of seen) {
      this.hop(inc.id, node, true)
      this.actors(inc)
    }
  }

  actors(inc: ItemBrief) {
    for (const a of this.d.items) if (a.kind === 'actor' && a.related.includes(inc.id)) this.hop(a.id, inc.id, true)
  }

  assessment(a: Assessment) {
    const node = this.item(a.item_id)
    this.precedents(a.item_id, node)
    // where it comes in: a dependency the item puts pressure on, or that the item itself names
    const brief = this.d.items.find((x) => x.id === a.item_id)
    for (const cp of this.d.triage?.chokepoints ?? []) if (cp.pressure.includes(a.item_id)) this.hop(cp.target, node, true)
    for (const t of brief?.targets ?? []) if (this.depends(a.component_id, t)) this.hop(t, node, true)
    // whether it reaches the component is what the assessment established, or did not
    this.hop(node, comp(a.component_id), a.applicability === 'confirmed')
    this.hop(comp(a.component_id), 'org', true)
    for (const act of a.actions) {
      if (act.type === 'patch') this.protect(comp(a.component_id), act.pin ? 'pin versions' : act.package && act.to ? `upgrade ${act.package} → ${act.to}` : 'upgrade')
      else if (act.type === 'watch' && act.targets) for (const t of act.targets) this.protect(t, 'watch outflows', comp(a.component_id))
      else if (act.type === 'watch' && act.addresses) this.protect(comp(a.component_id), `alert on ${act.addresses.length} addresses`)
      else if (act.type === 'playbook') this.protect(comp(a.component_id), 'response playbook')
    }
  }

  chokepoint(cp: Chokepoint) {
    const tri = this.d.triage
    for (const p of cp.pressure) {
      const node = this.item(p)
      this.hop(cp.target, node, true)
      for (const a of tri?.assessments.filter((x) => x.item_id === p && PRIORITY.includes(x.priority)) ?? []) this.assessment(a)
    }
    const exposed = cp.exposures?.length
      ? cp.exposures.map((e) => e.component)
      : (this.d.org?.dependencies.filter((x) => x.target === cp.target).map((x) => x.component) ?? [])
    for (const c of exposed) {
      this.hop(cp.target, comp(c), established(this.depends(c, cp.target)))
      this.hop(comp(c), 'org', true)
    }
    for (const id of cp.related_assessments) {
      const a = tri?.assessments.find((x) => x.id === id)
      if (a && PRIORITY.includes(a.priority)) this.assessment(a)
    }
    // of the findings' countermeasures, those acting on this dependency or on what relies on it
    this.guard = this.guard.filter((g) => g.at === cp.target || g.at.startsWith('c:'))
    for (const v of cp.verified_by) this.protect(cp.target, `checked by ${v.by}`)
  }

  incident(inc: Incident) {
    const target = inc.event.target ?? null
    const affects = new Set(inc.plan?.affects ?? [])
    for (const x of this.d.org?.dependencies ?? []) if (x.target === target) affects.add(x.component)
    for (const c of affects) {
      this.hop(target, comp(c), !!target && established(this.depends(c, target)))
      this.hop(comp(c), 'org', true)
    }
    // the outflow itself, as observed on chain
    for (const f of inc.event.flows ?? []) if (f.dst) this.hop(target, f.dst, true)
    const ctl = new Map(this.d.controls.map((c) => [c.id, c]))
    const done = new Set((inc.executions ?? []).map((e) => e.control))
    for (const act of inc.plan?.actions ?? []) {
      const c = act.control ? ctl.get(act.control) : undefined
      if (!c) continue // a step that names no prepared control has no place on the map
      for (const at of c.components ?? []) this.protect(comp(at), `${done.has(c.id) ? '✓ ' : ''}${c.name}`)
    }
  }

  record(it: ItemBrief) {
    if (it.kind === 'actor') {
      for (const r of it.related) {
        const inc = this.d.items.find((x) => x.id === r)
        this.hop(it.id, r, true)
        for (const t of inc?.targets ?? []) this.hop(r, t, true)
      }
      return
    }
    if (it.kind === 'incident') this.actors(it)
    for (const t of it.targets) this.hop(it.id, t, true)
  }

  done(title: string, subject: string | null, near: (string | null)[]): Emphasis {
    const has = (id: string | null): id is string => !!id && this.d.has(id)
    const risk = this.risk.filter((h) => has(h.from) && has(h.to))
    const guard = this.guard.filter((g) => has(g.at)).map((g) => (g.to && !has(g.to) ? { at: g.at, label: g.label } : g))
    const focus = [...new Set([subject, ...near].filter(has))]
    const nodes = new Set<string>(focus)
    for (const h of risk) nodes.add(h.from).add(h.to)
    for (const g of guard) {
      nodes.add(g.at)
      if (g.to) nodes.add(g.to)
    }
    return { title, subject: has(subject) ? subject : null, risk, guard, nodes: [...nodes], focus }
  }
}

/** What to draw for the selection, or for the open incident. */
export function emphasisFor(sel: Selection, d: EmphasisData): Emphasis | null {
  if (!sel) return null
  const b = new Builder(d)
  const tri = d.triage
  switch (sel.kind) {
    case 'assessment': {
      const a = tri?.assessments.find((x) => x.id === sel.id)
      if (!a) return null
      b.assessment(a)
      return b.done(a.title, b.item(a.item_id), [comp(a.component_id), 'org'])
    }
    case 'chokepoint': {
      const cp = tri?.chokepoints.find((x) => x.id === sel.id)
      if (!cp) return null
      b.chokepoint(cp)
      return b.done(cp.title, cp.target, [...b.reached(cp.target), 'org'])
    }
    case 'incident': {
      const inc = d.incidents.find((x) => x.id === sel.id)
      if (!inc) return null
      b.incident(inc)
      return b.done(inc.event.title, inc.event.target ?? null, [...b.reached(inc.event.target), 'org'])
    }
    case 'component': {
      if (sel.id === '__org') return b.done(d.org?.name ?? '', 'org', d.org?.components.map((c) => comp(c.id)) ?? [])
      const c = d.org?.components.find((x) => x.id === sel.id)
      for (const a of tri?.assessments ?? []) if (a.component_id === sel.id && PRIORITY.includes(a.priority)) b.assessment(a)
      return b.done(c?.name ?? sel.id, comp(sel.id), ['org', ...(c?.depends_on ?? [])])
    }
    case 'cluster': {
      const cp = tri?.chokepoints.find((x) => x.target === sel.id)
      if (cp) b.chokepoint(cp)
      return b.done(cp?.title ?? sel.id, sel.id, b.reached(sel.id))
    }
    case 'item': {
      const it = d.items.find((x) => x.id === sel.id)
      if (it) b.record(it)
      // what it hit, and who was behind it
      const behind = b.risk.filter((h) => h.to === sel.id).map((h) => h.from)
      return b.done(it?.title.split(' — ')[0] ?? sel.id, b.item(sel.id), [...(it?.targets ?? []), ...behind])
    }
    case 'request': {
      const r = d.community?.needs.find((x) => x.id === sel.id)
      if (!r) return null
      return b.done(r.target, r.target, d.community?.members.filter((m) => m.depends_on.includes(r.target)).map((m) => `mem:${m.id}`) ?? [])
    }
    case 'member': {
      const m = d.community?.members.find((x) => x.id === sel.id)
      return b.done(m?.name ?? sel.id, `mem:${sel.id}`, m?.depends_on ?? [])
    }
    case 'provider':
      // the verifier hub: it and what its modules correspond to
      return b.done('Your modules and services', 'ver', ['ver'])
  }
}
