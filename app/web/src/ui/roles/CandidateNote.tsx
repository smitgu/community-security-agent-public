import { useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { pressable } from '../pressable'

export type Note = { id: string; row: string; text: string; written: string; at: string; by?: { name?: string } }
type Preview = { row: string; text: string; replacements: unknown[]; digest: string }

/** A member's note on why a candidate standard matters to it. It passes on to the deployment's operator, in the
 *  standards input report. The TLP:GREEN preview replaces the organization's name and internal names
 *  and omits the member's name. The member sees it before saving. */
export function CandidateNote({ oid, row, notes, onChange }: { oid: string; row: string; notes: Note[]; onChange: () => void }) {
  const push = useStore((s) => s.pushToast)
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const mine = notes.filter((n) => n.row === row)
  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setProblem(null)
    try {
      await fn()
    } catch (e: any) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }
  const show = () =>
    run(async () => setPreview(await api.post<Preview>(`/orgs/${oid}/standards/notes/preview`, { row, note: text })))
  const save = () =>
    run(async () => {
      await api.post(`/orgs/${oid}/standards/notes`, { row, note: text, seen: preview?.digest })
      push('Your note passes on to the operator as shown, without your name', 'good')
      setText('')
      setPreview(null)
      setOpen(false)
      onChange()
    })
  const withdraw = (id: string) =>
    run(async () => {
      await api.del(`/orgs/${oid}/standards/notes/${id}`)
      onChange()
    })
  return (
    <div className="cand-note">
      {mine.map((n) => (
        <div key={n.id} className="muted">
          Your note, as it passes on ({n.at.slice(0, 10)}): “{n.text}”{' '}
          <a className="ref-link" {...pressable(() => withdraw(n.id))}>withdraw</a>
        </div>
      ))}
      {!open ? (
        <a className="ref-link" {...pressable(() => setOpen(true))}>
          Why it matters to you →
        </a>
      ) : (
        <div className="cn-form">
          <textarea aria-label="Why this candidate matters to you" rows={3} maxLength={600} value={text}
            onChange={(e) => (setText(e.target.value), setPreview(null))}
            placeholder="What it would let you do, or what you cannot share or ask today without it" />
          {preview && (
            <div className="cn-preview">
              <span className="muted">As it passes on (TLP:GREEN, without your name; {preview.replacements.length} replaced):</span>
              <div>“{preview.text}”</div>
            </div>
          )}
          {problem && <div className="mp-err">{problem}</div>}
          <div className="row">
            <button className="btn sm" disabled={busy || !text.trim()} onClick={show}>
              {busy && !preview ? <span className="spin" /> : null} Show it as it passes on
            </button>
            <button className="btn sm primary" disabled={busy || !preview} onClick={save}>
              Pass it on to the operator
            </button>
            <button className="btn sm ghost" onClick={() => (setOpen(false), setPreview(null))}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
