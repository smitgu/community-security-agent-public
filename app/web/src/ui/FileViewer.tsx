import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { utc } from '../decided'
import { removedFile, removedText } from '../removed'

export function FileViewer() {
  const fv = useStore((s) => s.fileView)!
  const oid = useStore((s) => s.bundle?.meta.id)
  const set = useStore((s) => s.set)
  const [text, setText] = useState<string | null>(null)
  const [source, setSource] = useState<{ source_url?: string | null; fetched_at: string; sha256: string } | null>(null)
  // a document the reader refuses: why, in place of its text (its agents do not read it either)
  const [notRead, setNotRead] = useState<string | null>(null)
  const hl = useRef<HTMLDivElement>(null)
  // a file a member removed: its content is no longer held, and what cites it says so
  const gone = removedFile(fv.path)
  useEffect(() => {
    if (!oid || gone) return
    api
      .get<{ text: string; source?: typeof source; notRead?: string }>(`/orgs/${oid}/file?path=${encodeURIComponent(fv.path)}`)
      .then((r) => { setText(r.text); setSource(r.source?.sha256 ? r.source : null); setNotRead(r.notRead ?? null) })
      .catch((e) => setText(`(file not available: ${e?.message ?? e})`))
  }, [fv.path, oid, gone])
  useEffect(() => {
    hl.current?.scrollIntoView({ block: 'center' })
  }, [text])
  return (
    <div className="scrim" onClick={() => set({ fileView: null })}>
      <div className="glass strong fileview" onClick={(e) => e.stopPropagation()}>
        <div className="hd">
          <span>
            {fv.path}
            {fv.line ? <span className="muted"> : {fv.line}{fv.end && fv.end !== fv.line ? `–${fv.end}` : ''}</span> : null}
          </span>
          <button className="btn sm ghost" onClick={() => set({ fileView: null })}>
            ✕
          </button>
        </div>
        {source && <div style={{ padding: '10px 16px', overflowWrap: 'anywhere', fontSize: 12 }}>
          {source.source_url && <div><a href={source.source_url} target="_blank" rel="noreferrer">{source.source_url}</a></div>}
          <span className="muted" title={source.sha256}>{utc(source.fetched_at)} · SHA-256 {source.sha256.slice(0, 12)}</span>
        </div>}
        {notRead && (
          <div className="mp-err" style={{ margin: '10px 16px' }}>
            <b>Left out of what your agents read</b>: {notRead}
          </div>
        )}
        {gone && (
          <div className="mp-err" style={{ margin: '10px 16px' }}>
            <b>Source removed</b>: {removedText(gone)}. What the analysis drew from it stays as it was, marked source removed,
            until the next analysis.
          </div>
        )}
        {!gone && <div className="code">
          {text === null ? (
            <div className="empty">
              <span className="spin" />
            </div>
          ) : (
            text.split('\n').map((l, i) => (
              <div
                key={i}
                className={`ln ${fv.line && i + 1 >= fv.line && i + 1 <= (fv.end ?? fv.line) ? 'hl' : ''}`}
                ref={fv.line === i + 1 ? hl : undefined}
              >
                <span className="no">{i + 1}</span>
                {l || ' '}
              </div>
            ))
          )}
        </div>}
      </div>
    </div>
  )
}
