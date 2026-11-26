import { api } from './api'
import { type Origin, useStore } from './store'
import type { ShareItem } from './ui/Sharing'

/** The organization's sharing drafts, as the server holds them. */
export async function loadShares(oid: string) {
  const d = await api.get<{ items: ShareItem[] }>(`/orgs/${oid}/shares`)
  useStore.getState().set({ shares: { ...useStore.getState().shares, [oid]: d.items } })
}

/** What started a draft, in words. */
export const TRIGGER: Record<string, string> = {
  need: 'a need about something you operate, maintain or can verify',
  incident: 'your incident',
  alert: 'an alert about something you operate, maintain or can verify',
  disclosure: 'your coordinated disclosure, under its embargo',
}

/** The draft's title as the screen shows it. */
export const shareTitle = (x: ShareItem) =>
  x.draft?.title ?? x.trigger.title ?? x.trigger.question ?? (x.trigger.kind === 'disclosure' ? x.trigger.name : undefined) ?? x.trigger.target ?? x.id

/** Where a draft opened from Use comes from: its incident, else the analysis. */
export function originOf(x: ShareItem): Origin {
  return x.trigger.kind === 'incident' && x.trigger.incident
    ? { kind: 'incident', id: x.trigger.incident }
    : { kind: 'use' }
}

export function ago(ts: number) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts))
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`
}
