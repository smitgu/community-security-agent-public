import { useEffect, useState, type ReactNode } from 'react'
import { api, ApiError } from '../api'
import { loadOrg } from '../App'
import { byText, utc } from '../decided'
import { loadFailed } from '../loads'
import { useStore } from '../store'
import type { OrgBundle } from '../types'

/** A stored file's path as it goes in a URL: each part encoded, its folders kept. */
const urlPath = (path: string) => path.split('/').map(encodeURIComponent).join('/')
type RestoreRow = NonNullable<OrgBundle['filesRestorable']>[number]

/** The organization's stored documents, each opening in the viewer and removable after a confirm step that says what
 *  goes (its stored record, in the selected backend when there is one) and what stays (what the analysis drew from it, marked source removed, until the next
 *  analysis); and the files members removed, with who and when. ``children``: what follows the list (the analysis). */
export function StoredFiles({ oid, disabled, children }: { oid: string; disabled: boolean; children?: ReactNode }) {
  const bundle = useStore((s) => s.bundle)
  const set = useStore((s) => s.set)
  const push = useStore((s) => s.pushToast)
  const subject = useStore((s) => s.auth?.subject)
  const platformName = useStore((s) => s.installation?.platform?.name)
  // the file whose removal waits for its confirm step, and the one being removed
  const [removing, setRemoving] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [preview, setPreview] = useState<{ checksum: string; name?: string; size_bytes?: number; restorable_days: number } | null>(null)
  const [adminMode, setAdminMode] = useState(false)
  const [problem, setProblem] = useState<{ message: string; reason?: string; restore?: string }>({ message: '' })
  const [restoreReady, setRestoreReady] = useState<string | null>(null)
  const files = bundle?.meta.files ?? []
  const removed = bundle?.filesRemoved ?? []
  const resumeKey = `orrery.file-removal.${subject}.${oid}`
  const showError = (e: any, restore?: string) => setProblem({ message: String(e.message ?? e), reason: e.data?.reason, restore })
  const reviewAdmin = async (path: string) => {
    setBusy(path); setAdminMode(true); setPreview(null); setProblem({ message: '' })
    try { setPreview(await api.post(`/orgs/${oid}/file-deletions/preview`, { path })) }
    catch (e) { showError(e) } finally { setBusy(null) }
  }
  useEffect(() => {
    try {
      const pending = JSON.parse(sessionStorage.getItem(resumeKey) ?? 'null')
      sessionStorage.removeItem(resumeKey)
      if (pending?.path && files.includes(pending.path)) {
        setRemoving(pending.path); reviewAdmin(pending.path)
      } else if (pending?.restore) setRestoreReady(pending.restore)
    } catch { /* no suspended removal */ }
  }, [resumeKey])
  const finish = async (path: string) => {
    setRemoving(null); setPreview(null); setAdminMode(false); setProblem({ message: '' })
    push(`${path} removed · what the analysis drew from it says source removed until you analyze again`, 'good')
    await loadOrg(oid)
  }
  const remove = async (path: string) => {
    setBusy(path)
    setProblem({ message: '' })
    try {
      await api.del(`/orgs/${oid}/files/${urlPath(path)}`)
      await finish(path)
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 403) await reviewAdmin(path)
      else showError(e)
    } finally {
      await loadOrg(oid).catch(loadFailed("your organization's files"))
      setBusy(null)
    }
  }
  const removeAsAdmin = async (path: string) => {
    if (!preview) return
    setBusy(path); setProblem({ message: '' })
    try { await api.post(`/orgs/${oid}/file-deletions`, { path, confirm: preview.checksum }); await finish(path) }
    catch (e: any) {
      if (e.status === 409) { await reviewAdmin(path); setProblem({ message: 'The file changed. Review the refreshed preview and confirm again.' }) }
      else showError(e)
    } finally { setBusy(null) }
  }
  const restore = async (row: RestoreRow) => {
    setBusy(row.path); setProblem({ message: '' })
    try {
      await api.post(`/orgs/${oid}/file-deletions/${encodeURIComponent(row.tombstone_id)}/restore`, { confirm: row.checksum })
      setRestoreReady(null); await loadOrg(oid); push(`${row.path} restored`, 'good')
    } catch (e) { showError(e, row.tombstone_id) } finally { setBusy(null) }
  }
  return (
    <section style={{ marginTop: 16 }}>
      <h3 style={{ fontSize: 14 }}>Documents · {files.length}</h3>
      <div style={{ maxHeight: removing ? 400 : 180, overflow: 'auto' }}>
        {files.map((path) => {
          const source = bundle?.meta.sources?.[path]
          return (
            <div key={path} style={{ padding: '6px 0', overflowWrap: 'anywhere' }}>
              <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                <button className="btn sm ghost" style={{ maxWidth: '100%', whiteSpace: 'normal', textAlign: 'left' }}
                  onClick={() => set({ diveOpen: false, fileView: { path } })}>{path}</button>
                {removing === path ? (
                  <>
                    <button className="btn sm" disabled={!!busy || (adminMode && !preview)} onClick={() => preview ? removeAsAdmin(path) : remove(path)}>
                      {busy === path ? <span className="spin" /> : null} {preview ? 'Confirm as administrator: remove ' : 'Confirm: remove '}{path}
                    </button>
                    <button className="btn sm ghost" disabled={!!busy} onClick={() => { setRemoving(null); setPreview(null); setProblem({ message: '' }) }}>Keep it</button>
                  </>
                ) : (
                  <button className="btn sm ghost" aria-label={`Remove ${path}`} disabled={disabled || !!busy}
                    onClick={() => { setRemoving(path); setPreview(null); setAdminMode(false); setProblem({ message: '' }) }}>Remove</button>
                )}
              </div>
              {removing === path && (
                <div className="muted" role="note" style={{ fontSize: 11 }}>
                  {platformName ? `Its record in ${platformName} is deleted.` : 'Its stored record is deleted.'} Findings drawn from it stay, marked source removed, until you analyze
                  again.
                  {preview && <p>Administrator removal · {preview.name ?? path}{preview.size_bytes != null ? ` · ${preview.size_bytes.toLocaleString()} bytes` : ''}.
                    {' '}Restorable for {preview.restorable_days} days. This confirmation applies to the current file; a changed file needs a new preview.</p>}
                </div>
              )}
              {source?.source_url && <div><a href={source.source_url} target="_blank" rel="noreferrer">{source.source_url}</a></div>}
              {source && <div className="muted" style={{ fontSize: 11 }} title={source.sha256}>
                {utc(source.fetched_at)} · SHA-256 {source.sha256.slice(0, 12)}
              </div>}
            </div>
          )
        })}
      </div>
      {problem.message && <div role="alert" className="mp-err">{problem.message}
        {adminMode && removing && problem.reason !== 'reauth_required' && <button className="btn sm" disabled={!!busy}
          onClick={() => reviewAdmin(removing)}>Refresh removal preview</button>}
        {problem.reason === 'reauth_required' && <a className="btn sm" href={`/api/auth/login?organization=${encodeURIComponent(oid)}&reauthenticate=1&next=${encodeURIComponent(location.pathname + location.search)}`}
          onClick={() => sessionStorage.setItem(resumeKey, JSON.stringify(problem.restore ? { restore: problem.restore } : { path: removing }))}>
          Confirm your identity and return
        </a>}
        {problem.reason === 'not_admin' && <p>An administrator of this organization can remove this app's record here.</p>}
      </div>}
      {removed.length > 0 && (
        <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
          Removed: {removed.map((r) => `${r.path} (by ${byText(r.by)}, ${utc(r.at)})`).join('; ')}
        </div>
      )}
      {!!bundle?.filesRestorable?.length && <div className="muted" style={{ marginTop: 8 }}>
        <b>Recently removed · can be restored</b>
        {bundle.filesRestorable.map((row) => <div key={row.tombstone_id}>
          {row.path} · until {utc(row.restorable_until)}{' '}
          <button className="btn sm ghost" disabled={!!busy} onClick={() => setRestoreReady(row.tombstone_id)}>Restore…</button>
          {restoreReady === row.tombstone_id && <span>Restore this file without replacing any file now at the same path?{' '}
            <button className="btn sm" disabled={!!busy} onClick={() => restore(row)}>Confirm restore</button>
            <button className="btn sm ghost" disabled={!!busy} onClick={() => setRestoreReady(null)}>Cancel</button>
          </span>}
        </div>)}
      </div>}
      {children}
    </section>
  )
}
