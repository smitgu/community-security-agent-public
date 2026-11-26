import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

/** A field the question asks for: ``name`` keys its answer. */
export type AskField = { name: string; label: string; required?: boolean; placeholder?: string; maxLength?: number }

/** The question before an action: its words, a sentence under them, the button's words (``danger``: it removes or
 *  gives up something) and the fields it asks for. */
export type Question = { question: string; detail?: string; action: string; danger?: boolean; fields?: AskField[] }

/** What the person answered: each field's text, trimmed (an empty record for a question with no field), or null when
 *  they cancelled. */
export type Answer = Record<string, string> | null

type Pending = Question & { resolve: (answer: Answer) => void }

/** Asking a person before an action in the page, without window.confirm or window.prompt,
 *  which an embedded browser (an app's browser pane) may not have, where the action then did nothing, or may answer
 *  itself. A modal dialog with the question, Cancel and a button that names the action; Escape, Cancel and a click
 *  beside it cancel; for an action that gives something up, Cancel has the focus. ``ask`` resolves once the person
 *  answers; the element goes where the component draws, and its clicks never reach what it is drawn in. */
export function useAsk(): [(question: Question) => Promise<Answer>, ReactNode] {
  const [pending, setPending] = useState<Pending | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const ask = useCallback((question: Question) => new Promise<Answer>((resolve) => {
    setPending((open) => {
      open?.resolve(null) // one question at a time: a new one cancels the one before
      return { ...question, resolve }
    })
  }), [])
  useEffect(() => {
    if (!pending || dialog.current?.open) return
    dialog.current?.showModal()
    dialog.current?.querySelector<HTMLElement>('[data-first]')?.focus()
  }, [pending])
  useEffect(() => () => pending?.resolve(null), [pending])
  const answer = (value: Answer) => {
    if (!pending) return
    pending.resolve(value)
    setPending(null)
  }
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const values = Object.fromEntries((pending?.fields ?? []).map((f) => [f.name, String(form.get(f.name) ?? '').trim()]))
    if ((pending?.fields ?? []).some((f) => f.required && !values[f.name])) return
    answer(values)
  }
  const element = pending
    ? createPortal(
        <dialog
          ref={dialog}
          className="glass strong ask-dialog"
          aria-labelledby="ask-question"
          onCancel={(e) => (e.preventDefault(), answer(null))}
          onClick={(e) => {
            e.stopPropagation()
            if (e.target === e.currentTarget) answer(null) // the backdrop: the form fills the dialog
          }}
          onKeyDown={(e) => e.stopPropagation()}
        >
          <form className="ask-form" onSubmit={submit}>
            <h2 id="ask-question">{pending.question}</h2>
            {pending.detail && <p className="sub">{pending.detail}</p>}
            {(pending.fields ?? []).map((f, i) => (
              <div className="field" key={f.name}>
                <label htmlFor={`ask-${f.name}`}>{f.label}</label>
                <input id={`ask-${f.name}`} name={f.name} type="text" autoComplete="off" required={f.required}
                  placeholder={f.placeholder} maxLength={f.maxLength} data-first={i === 0 || undefined} />
              </div>
            ))}
            <div className="ask-actions">
              <button type="button" className="btn" onClick={() => answer(null)}
                data-first={(!pending.fields?.length && pending.danger) || undefined}>
                Cancel
              </button>
              <button type="submit" className={`btn ${pending.danger ? 'danger' : 'primary'}`}
                data-first={(!pending.fields?.length && !pending.danger) || undefined}>
                {pending.action}
              </button>
            </div>
          </form>
        </dialog>,
        document.body,
      )
    : null
  return [ask, element]
}
