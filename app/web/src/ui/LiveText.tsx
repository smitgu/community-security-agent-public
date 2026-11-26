import { useEffect, useState } from 'react'
import { useStore } from '../store'

/** The model's live output. A step's reply is JSON, so the
 *  thought and the tools it is about to call are pulled out as they arrive; anything else (a long
 *  final answer) shows as its latest lines. It folds away when the step completes. */
export function LiveText({ k, label = 'writing', waiting = false }: { k: string; label?: string; waiting?: boolean }) {
  const text = useStore((s) => s.live[k])
  const since = useStore((s) => s.liveSince[k])
  const [mounted] = useState(() => Date.now())
  const [, tick] = useState(0)
  useEffect(() => {
    if (!waiting || text) return
    const t = setInterval(() => tick((x) => x + 1), 1000)
    return () => clearInterval(t)
  }, [waiting, text])
  if (!text) {
    if (!waiting) return null
    // Before its first words the model reads the work so far and thinks; not every model streams that
    // thinking (Sonnet on Vertex does not), so a long silence here is the model working, not a stall.
    const secs = Math.max(0, Math.round((Date.now() - (since ?? mounted)) / 1000))
    return (
      <div className="live-text waiting">
        <div className="lt-h">
          <span className="spin" /> no output yet · {fmt(secs)}
        </div>
        {secs >= 15 && (
          <div className="lt-hint">
            The model is reading the work so far and thinking before it writes (not every model streams its
            thinking), or a tool is running.
          </div>
        )}
      </div>
    )
  }
  const thought = /"thought"\s*:\s*"((?:[^"\\]|\\.)*)/.exec(text)?.[1]
  const tools = [...text.matchAll(/"tool"\s*:\s*"([a-z_]+)"/g)].map((m) => m[1])
  const isFinal = /"final"\s*:/.test(text)
  const tail = text.slice(-420)
  return (
    <div className="live-text">
      <div className="lt-h">
        <span className="caret" /> {isFinal ? 'writing the answer' : label} · {text.length.toLocaleString()} chars streamed
      </div>
      {thought && !isFinal ? (
        <div className="lt-thought">{unescape(thought)}</div>
      ) : (
        <pre className="lt-raw">{tail}</pre>
      )}
      {!!tools.length && !isFinal && <div className="lt-tools">next: {tools.join(', ')}</div>}
    </div>
  )
}

function fmt(s: number) {
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}

function unescape(s: string) {
  try {
    return JSON.parse(`"${s.replace(/\\$/, '')}"`)
  } catch {
    return s.replace(/\\n/g, ' ').replace(/\\"/g, '"')
  }
}
