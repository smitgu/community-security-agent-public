import { UploadGuide } from './UploadGuide'
import { useRef, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { loadFailed } from '../loads'
import { loadOrg } from '../App'
import type { Sample } from '../types'
import { CloseButton } from './Collapse'
import { byWhy, leftOutText, NOT_READ, NOT_READ_WHY, notAddedText, pickUpTo, uploadBatches, withoutNotRead, type Picked,
  type Skipped } from '../uploads'
import { platformDown } from '../platformState'
import { StoredFiles } from './StoredFiles'
import { count } from '../count'
import { inUse } from '../modelNames'

/** The workspace of the organization the person acts for (made when a member first acts for it): it takes files, its
 *  sample's files, public documents or a note, and a new analysis, so a failed step can simply be tried again. Acting
 *  for no organization there is no workspace: the person chooses one first. */
export function DivePanel() {
  const set = useStore((s) => s.set)
  const sys = useStore((s) => s.platformHealth)
  const installation = useStore((s) => s.installation)
  const trial = installation?.trial
  const platform = installation?.platform?.name
  const platformName = platform ?? 'Platform'
  const trialAgent = trial?.status.find((port) => port.port === 'agent')?.description.split('\n')[0]
  const samples = useStore((s) => s.samples)
  const auth = useStore((s) => s.auth)
  const bundle = useStore((s) => s.bundle)
  const stopPending = useStore((s) => s.analysisStopPending)
  // the files picked, and what was picked but is not sent, with why (past what one upload takes, a dependency or build
  // folder): one state, changed from what it holds when the change runs, so a pick made while a dropped folder is read
  // or while files are sent is never lost
  const [picked, setPicked] = useState<{ files: Picked[]; leftOut: Skipped[] }>({ files: [], leftOut: [] })
  const { files, leftOut } = picked
  const [url, setUrl] = useState('')
  const [includeSubpages, setIncludeSubpages] = useState(false)
  const [maxPages, setMaxPages] = useState(10)
  const [text, setText] = useState('')
  const [noteName, setNoteName] = useState('note.txt')
  const [over, setOver] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  // what the last upload stored, and each file it did not add, with why (said until the next upload or dismissed)
  const [result, setResult] = useState<{ stored: number; skipped: Skipped[] } | null>(null)
  const pick = useRef<HTMLInputElement>(null)
  const pickDir = useRef<HTMLInputElement>(null)

  const addPicked = (arr: Picked[], skipped: Skipped[] = []) =>
    setPicked((cur) => {
      const r = pickUpTo(cur.files, arr)
      return { files: r.files, leftOut: [...cur.leftOut, ...skipped, ...r.leftOut] }
    })
  // a chosen folder's dependency, build and version-control folders are left out before they take any place
  const addList = (list: FileList | File[]) => {
    const r = withoutNotRead(Array.from(list).map((f) => ({ file: f, path: (f as any).webkitRelativePath || f.name })))
    addPicked(r.files, r.skipped)
  }

  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault()
    setOver(false)
    const out: Picked[] = []
    const skipped: Skipped[] = []
    const walk = async (entry: any, prefix: string): Promise<void> => {
      if (entry.isFile) {
        await new Promise<void>((res) => entry.file((f: File) => (out.push({ file: f, path: prefix + f.name }), res())))
      } else if (entry.isDirectory) {
        const reader = entry.createReader()
        const read = (): Promise<any[]> => new Promise((res) => reader.readEntries(res))
        let batch = await read()
        while (batch.length) {
          for (const ch of batch) {
            if (ch.isDirectory && NOT_READ.includes(ch.name)) {
              skipped.push({ path: `${prefix}${entry.name}/${ch.name}/`, why: NOT_READ_WHY })
              continue
            }
            await walk(ch, prefix + entry.name + '/')
          }
          batch = await read()
        }
      }
    }
    const its = Array.from(e.dataTransfer.items)
    for (const it of its) {
      const en = (it as any).webkitGetAsEntry?.()
      if (en) await walk(en, '')
    }
    if (!out.length && !skipped.length) addList(e.dataTransfer.files)
    else addPicked(out, skipped)
  }

  const own = auth?.org ?? null
  const stored = own && bundle?.meta.id === own ? bundle.meta.files.length : 0
  const removed = own && bundle?.meta.id === own ? (bundle.filesRemoved?.length ?? 0) : 0
  // a sample organization is offered its own sample; an organization that is no sample may try any
  const offered = samples.filter((s) => !samples.some((x) => x.id === own) || s.id === own)

  /** The organization this sign-in acts for: its workspace exists from the first request made for it. */
  const actingOrg = async (): Promise<string> => {
    if (!own) throw new Error('you act for no organization now: choose one first')
    return own
  }

  const analyze = async (oid: string) => {
    if (useStore.getState().analysisStopPending) return
    setBusy('Starting the analysis…')
    await loadOrg(oid)
    if (useStore.getState().analysisStopPending) { setBusy(null); return }
    useStore.getState().set({ progress: [], analysisError: null, selection: null })
    await api.post(`/orgs/${oid}/analyze`, {})
    useStore.getState().set({ analyzing: true, diveOpen: false })
  }

  const run = async (what: 'sample' | 'files' | 'stored', sample?: Sample, startAnalysis = true) => {
    if (startAnalysis && useStore.getState().analysisStopPending) return
    setFailed(null)
    setResult(null)
    let step = 'Opening the workspace'
    try {
      const oid = await actingOrg()
      if (what === 'sample' && sample) {
        step = `Storing ${sample.name}'s files`
        setBusy(`Storing ${sample.name}'s files in ${trial ? 'this workspace' : platformName}…`)
        await api.post(`/orgs/${oid}/sample/${sample.id}`)
      } else if (what === 'files') {
        step = 'Uploading the files'
        // the files picked when it was asked (this render's): what is picked meanwhile stays picked
        const { batches, skipped } = uploadBatches(files)
        let sent = 0
        let stored = 0
        for (const chunk of batches) {
          setBusy(`Uploading files ${sent + 1}–${sent + chunk.length} of ${files.length}…`)
          const result = await api.upload<{ added: string[]; skipped?: Skipped[] }>(`/orgs/${oid}/files`, chunk.map((f) => f.file), chunk.map((f) => f.path))
          sent += chunk.length
          stored += result.added.length
          skipped.push(...(result.skipped ?? []))
        }
        // what was sent (stored or refused) is no longer picked: sending it again would bring the same answer
        setPicked((cur) => ({ files: cur.files.filter((f) => !files.includes(f)),
          leftOut: cur.leftOut.filter((s) => !leftOut.includes(s)) }))
        if (skipped.length) setResult({ stored, skipped })
        if (!stored) {
          await loadOrg(oid)
          throw new Error('no file was stored')
        }
        if (skipped.length) {
          // some files were not added: the list stays in view, and the analysis waits for the person to start it
          await loadOrg(oid)
          useStore.getState().pushToast(notAddedText(skipped, stored), 'warn')
          setBusy(null)
          return
        }
      }
      if (startAnalysis) {
        step = 'Starting the analysis'
        await analyze(oid)
      } else {
        await loadOrg(oid)
        useStore.getState().pushToast(what === 'files' ? `${files.length} ${files.length === 1 ? 'file' : 'files'} stored` : 'Files added', 'good')
      }
      setBusy(null)
    } catch (e: any) {
      setBusy(null)
      useStore.getState().set({ analyzing: useStore.getState().analysisStopPending })
      const msg = `${step} failed: ${String(e.message ?? e)}`
      setFailed(msg)
      useStore.getState().pushToast(msg, 'bad')
    }
  }

  const readSource = async (kind: 'url' | 'text') => {
    setFailed(null)
    setBusy(kind === 'url' ? 'Reading the public document…' : 'Storing the text…')
    try {
      const oid = await actingOrg()
      const result = await api.post<{ added: string[]; errors?: { url: string; error: string }[]; limited?: boolean }>(
        `/orgs/${oid}/documents/${kind}`, kind === 'url'
          ? { url, include_subpages: includeSubpages, max_pages: maxPages } : { name: noteName, text })
      const partial = !!result.errors?.length || result.limited
      if (!partial) {
        if (kind === 'url') setUrl('')
        else setText('')
      }
      await loadOrg(oid)
      useStore.getState().pushToast(`${count(result.added.length, 'document')} added`, 'good')
      if (partial) setFailed(`${count(result.added.length, 'document')} added.${result.limited ? ' Acquisition limit reached.' : ''} ${result.errors?.map((x) => `${x.url}: ${x.error}`).join('; ') ?? ''}`)
    } catch (e: any) {
      setFailed(String(e.message ?? e))
      if (own) await loadOrg(own).catch(loadFailed("your organization's analysis"))
    } finally {
      setBusy(null)
    }
  }

  if (!own)
    return (
      <div className="scrim" onClick={() => set({ diveOpen: false })}>
        <div className="glass strong modal" onClick={(e) => e.stopPropagation()}>
          <div className="kicker">No organization</div>
          <h2 style={{ marginTop: 6 }}>You act for no organization now</h2>
          <p className="sub">
            {trial ? 'Choose a sample workspace on the first screen or in your account menu.' : (
              <>
                An organization's files and analysis belong to it, and its members reach them while acting for it.
                Choose the organization you act for on the first screen or in your account menu.
                For access, ask {platform ? `${platform}'s platform administrator` : 'a platform administrator'} to add you,
                or ask an organization administrator for an invitation.
              </>
            )}
          </p>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button className="btn" onClick={() => set({ diveOpen: false })}>
              Close
            </button>
          </div>
        </div>
      </div>
    )

  return (
    <div className="scrim" onClick={() => !busy && set({ diveOpen: false })}>
      <div className="glass strong modal" onClick={(e) => e.stopPropagation()}>
        <CloseButton onClose={() => set({ diveOpen: false })} label="Close the workspace" disabled={!!busy} />
        <div className="kicker">{auth?.orgName ?? own}'s {trial ? 'workspace' : 'private workspace'}</div>
        <h2 style={{ marginTop: 6 }}>{stored ? 'Add documents' : 'Dive in'}</h2>
        <p className="sub">
          {trial
            ? 'Load the bundled sample files or add your own sample documents.'
            : 'Upload source code, configuration, SBOMs and design documents. Orrery reads them to place your systems on the chain, then matches them against live threat intelligence.'}
          {' A file uploaded again under the same path replaces the stored one; the analysis then runs on all stored files.'}
        </p>
        <div className="row" style={{ gap: 10, marginBottom: 10 }}>
          <span className="muted" style={{ fontSize: 12 }}>
            {bundle?.meta.name ?? auth?.orgName ?? own} · {stored} file{stored === 1 ? '' : 's'} stored
          </span>
        </div>
        <div
          className={`drop ${over ? 'over' : ''}`}
          onDragOver={(e) => {
            e.preventDefault()
            setOver(true)
          }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
          onClick={() => pick.current?.click()}
        >
          <strong>Drop a folder, files or a .zip here</strong>
          code · package manifests & lockfiles · docker-compose · SBOM (CycloneDX) · runbooks & architecture docs · PDF
          <div className="row" style={{ justifyContent: 'center', marginTop: 10 }} onClick={(e) => e.stopPropagation()}>
            <button className="btn sm" onClick={() => pick.current?.click()}>
              Choose files
            </button>
            <button className="btn sm" onClick={() => pickDir.current?.click()}>
              Choose folder
            </button>
          </div>
          <input ref={pick} type="file" multiple hidden onChange={(e) => e.target.files && addList(e.target.files)} />
          <input ref={pickDir} type="file" multiple hidden {...({ webkitdirectory: '' } as any)} onChange={(e) => e.target.files && addList(e.target.files)} />
          {files.length > 0 && (
            <div className="filelist" onClick={(e) => e.stopPropagation()}>
              {/* a file picked by mistake leaves the selection before anything is sent */}
              {files.map((f, i) => (
                <div key={i} className="row" style={{ gap: 6 }}>
                  <span className="fl-path" style={{ flex: 1, minWidth: 0, overflowWrap: 'anywhere' }}>{f.path}</span>
                  <button className="btn sm ghost" disabled={!!busy} aria-label={`Leave ${f.path} out`} title="Leave it out of this upload"
                    onClick={() => setPicked((cur) => ({ ...cur, files: cur.files.filter((x) => x !== f) }))}>
                    ✕
                  </button>
                </div>
              ))}
              <button className="btn sm ghost" disabled={!!busy} onClick={() => setPicked({ files: [], leftOut: [] })}>
                Clear selection
              </button>
            </div>
          )}
          {result && (
            <div className="mp-note not-added" role="status" onClick={(e) => e.stopPropagation()}>
              {notAddedText(result.skipped, result.stored)}{' '}
              {result.stored > 0 && 'Analyze the stored documents below when you are ready. '}
              <button className="btn sm ghost" onClick={() => setResult(null)}>
                Dismiss
              </button>
              <ul className="not-added-list">
                {byWhy(result.skipped).map(([why, list]) => list.map((s) => (
                  <li key={`${why}:${s.path}`}>
                    <span className="mono">{s.path}</span>{s.count != null ? ` (${s.count} ${s.count === 1 ? 'file' : 'files'})` : ''}: {why}
                  </li>
                )))}
              </ul>
            </div>
          )}
          {leftOut.length > 0 && (
            <div className="mp-note left-out" role="status" onClick={(e) => e.stopPropagation()}>
              {leftOutText(leftOut)}{' '}
              <button className="btn sm ghost" onClick={() => setPicked((cur) => ({ ...cur, leftOut: [] }))}>
                Dismiss
              </button>
            </div>
          )}
        </div>
        <div className="row" style={{ justifyContent: 'flex-end', marginTop: 14, flexWrap: 'wrap' }}>
          <span className="muted" style={{ marginRight: 'auto', fontSize: 11.5 }}>
            {trial
              ? (!sys?.ok ? 'The local trial backend is unavailable.' : trialAgent || 'Analysis uses the local trial agent.')
              : (!sys?.ok ? `${platformName} ${platformDown(sys)} — the agent needs it to analyze`
                : sys.agent?.ready === false ? `The agent cannot analyze yet: ${sys.agent.problem}`
                : `${platformName}'s agent with Orrery's skills · your model ${inUse(sys.agent) || 'not said'}`)}
          </span>
          <button className="btn" disabled={!files.length || !!busy} onClick={() => run('files', undefined, false)}>
            Add files
          </button>
          <button className="btn primary" disabled={!files.length || !!busy || stopPending} onClick={() => run('files')}>
            {busy && files.length ? <span className="spin" /> : null} Analyze {files.length ? count(files.length, 'file') : ''}
          </button>
        </div>
        <div className="field" style={{ marginTop: 16 }}>
          <label htmlFor="document-url">Public document URL</label>
          <div className="row" style={{ flexWrap: 'wrap' }}>
            <label><input type="checkbox" checked={includeSubpages} disabled={!!busy}
              onChange={(e) => setIncludeSubpages(e.target.checked)} /> Include pages under this URL</label>
            {includeSubpages && <label>Page limit <input type="number" min={1} max={50} value={maxPages} disabled={!!busy}
              style={{ width: 64 }} onChange={(e) => setMaxPages(Math.max(1, Math.min(50, Number(e.target.value) || 1)))} /></label>}
          </div>
          <div className="row">
            <input id="document-url" type="url" placeholder="https://…" value={url} disabled={!!busy}
              onChange={(e) => setUrl(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
            <button className="btn" disabled={!!busy || !/^https?:\/\//.test(url.trim())} onClick={() => readSource('url')}>Read</button>
          </div>
        </div>
        <div className="field">
          <label htmlFor="document-text">Text</label>
          <input type="text" aria-label="Document name" value={noteName} disabled={!!busy} onChange={(e) => setNoteName(e.target.value)} />
          <textarea id="document-text" value={text} disabled={!!busy} rows={4} onChange={(e) => setText(e.target.value)} />
          <button className="btn" disabled={!!busy || text.trim().length < 20 || !noteName.trim()} onClick={() => readSource('text')}>Read the text</button>
        </div>
        {(stored > 0 || removed > 0) && (
          <StoredFiles oid={own} disabled={!!busy}>
            {stored > 0 && (
              <button className="btn primary" disabled={!!busy || files.length > 0 || stopPending} onClick={() => run('stored')} style={{ marginTop: 10 }}>
                Analyze the stored documents
              </button>
            )}
          </StoredFiles>
        )}
        <UploadGuide />
        <div className="or">OR</div>
        {offered.map((s) => (
          <div className="sample-card" key={s.id}>
            <div className="ic" />
            <div style={{ flex: 1 }}>
              <strong>{s.id === own ? `Load ${s.name}'s sample files` : `Use the sample: ${s.name}`}</strong>
              <p>{s.summary}</p>
            </div>
            <button className="btn gold" disabled={!!busy || stopPending} onClick={() => run('sample', s)}>
              {busy && !files.length ? <span className="spin" /> : null} Load sample
            </button>
          </div>
        ))}
        {busy && <div className="note">{busy}</div>}
        {failed && !busy && (
          <div className="mp-err">
            {failed.replace(/\.+$/, '')}. Nothing is lost: the workspace and the files already stored stay; try the same step again
            {stored > 0 ? ', or analyze the stored files' : ''}.
          </div>
        )}
      </div>
    </div>
  )
}
