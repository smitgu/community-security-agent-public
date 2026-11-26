import { useState } from 'react'
import { api } from '../../api'
import { openShare } from '../../navigate'
import { loadWork, useWork } from '../../roles'
import { useStore } from '../../store'
import { pressable } from '../pressable'
import { RoleStep } from './RolePanel'
import { utc } from '../../decided'

const at = utc // every time on the screens in UTC, with the zone

/** Coordinated disclosure: each embargo this organization discloses under (it is a link's sending side), with its
 *  affected parties, what it is about and its release. Its agent drafts the advisory, at AMBER+STRICT: the parties and
 *  the organizations that depend on what it is about first (named as recipients), every member as GREEN at the
 *  release. The draft is reviewed and approved like any other, below. */
export function Disclosures() {
  const oid = useStore((s) => s.orgId)
  const files = useStore((s) => s.bundle?.meta.files.length ?? 0)
  const set = useStore((s) => s.set)
  const push = useStore((s) => s.pushToast)
  const work = useWork()
  const shares = useStore((s) => (s.orgId ? s.shares[s.orgId] : undefined))
  const platformName = useStore((s) => s.installation?.platform?.name)
  const [busy, setBusy] = useState<string | null>(null)
  const list = work?.disclosures ?? []
  if (!oid || !list.length) return <RoleStep screen="share" section="drafts" />
  const start = async (rid: string) => {
    setBusy(rid)
    try {
      await api.post(`/orgs/${oid}/disclosures`, { relationship: rid })
      push('Your agent is drafting the advisory: it waits below for your review', 'info')
      await loadWork(oid)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="share-panel" role="region" aria-label="Coordinated disclosures">
      <RoleStep screen="share" section="drafts" />
      <div className="sp-h">Coordinated disclosure · under an embargo</div>
      {list.map((e) => {
        // the drafts as the live stream keeps them, else as the server listed them
        const drafts = shares
          ? shares.filter((x) => x.trigger.kind === 'disclosure' && x.trigger.relationship === e.relationship)
          : e.drafts
        const drafted = drafts.find((d) => ['waiting', 'ready', 'drafting', 'published'].includes(d.status))
        return (
          <div key={e.relationship} className={`share-card ${e.state === 'in force' ? 'ready' : ''}`}>
            <div className="sc-h">
              <span className="tag tlp amber-strict">AMBER+STRICT</span>
              <b>{e.name}</b>
              <span className="muted">
                {e.state === 'in force'
                  ? `in force; released to every member as GREEN at ${at(e.release_at)}`
                  : e.state === 'released'
                    ? `released at ${at(e.release_at)}`
                    : `starts at ${at(e.valid_from)}`}
              </span>
            </div>
            <div className="sc-body">
              <div className="sc-line">
                About {e.aboutNames.join(', ') || 'no target named'}. First to {e.parties.map((p) => p.name).join(', ')}, and, named as
                recipients, the organizations that depend on it{e.acknowledge ? '; each acknowledges receipt' : ''}.
              </div>
              {!files && (
                <div className="muted sc-note">
                  Your agent drafts the advisory from your own files: load them first (
                  <a className="ref-link" {...pressable(() => set({ mode: 'use', diveOpen: true }))}>Dive in</a>).
                </div>
              )}
              {!drafted && drafts.some((d) => d.status === 'error') && (
                <div className="mp-err">The last draft failed: {drafts.find((d) => d.status === 'error')?.error}</div>
              )}
            </div>
            <div className="sc-act">
              {drafted ? (
                <button className="btn sm" onClick={() => openShare({ kind: 'draft', id: drafted.id })}>
                  {drafted.status === 'drafting' ? 'Being drafted' : drafted.status === 'waiting' ? `Waits for ${platformName ?? 'the agent'}`
                    : drafted.status === 'published' ? 'Published' : 'Review the advisory'} →
                </button>
              ) : (
                <button className="btn sm primary" disabled={e.state !== 'in force' || !files || !!busy} onClick={() => start(e.relationship)}
                  title={!files ? 'Your agent drafts the advisory from your own files: load them first' : undefined}>
                  {busy === e.relationship ? <span className="spin" /> : null} Prepare the advisory under this embargo
                </button>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
