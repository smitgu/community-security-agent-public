import type { ReactNode } from 'react'
import { linkify, opens, openRef, parseRef, refLabel } from './Refs'
import { pressable } from './pressable'

function flanking(text: string, at: number, marker: string) {
  const before = text[at - 1] ?? ' '
  const after = text[at + 1] ?? ' '
  const punctuation = /[\p{P}\p{S}]/u
  const beforeSpace = /\s/u.test(before)
  const afterSpace = /\s/u.test(after)
  const beforePunctuation = punctuation.test(before)
  const afterPunctuation = punctuation.test(after)
  const left = !afterSpace && (!afterPunctuation || beforeSpace || beforePunctuation)
  const right = !beforeSpace && (!beforePunctuation || afterSpace || afterPunctuation)
  return { opens: left && (marker === '*' || !right || beforePunctuation),
    closes: right && (marker === '*' || !left || afterPunctuation) }
}

/** Small Markdown renderer for model answers: headings, lists, emphasis, bold, code, paragraphs. */
function inline(s: string, key: string): ReactNode[] {
  const out: ReactNode[] = []
  const tokens = [...s.matchAll(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|\\[*_]|\*|_+)/g)]
  const openByMarker = new Map<string, number>()
  const emphasisEnds = new Map<number, number>()
  for (const [index, token] of tokens.entries()) {
    const marker = token[0]
    if (marker !== '*' && marker !== '_') continue
    const { opens, closes } = flanking(s, token.index, marker)
    const opener = openByMarker.get(marker)
    if (closes && opener !== undefined && token.index > tokens[opener].index + tokens[opener][0].length) {
      emphasisEnds.set(opener, index)
      openByMarker.delete(marker)
    } else if (opens) {
      openByMarker.set(marker, index)
    }
  }
  let last = 0
  let i = 0
  for (let index = 0; index < tokens.length; index++) {
    const m = tokens[index]
    const t = m[0]
    const end = emphasisEnds.get(index)
    if (/^[*_]+$/.test(t) && end === undefined) continue
    if (m.index > last) out.push(...linkify(s.slice(last, m.index), `${key}-t${i++}`))
    if (end !== undefined) {
      const inner = s.slice(m.index + 1, tokens[end].index)
      out.push(<em key={`${key}-${i++}`}>{inline(inner, `${key}-em${i}`)}</em>)
      index = end
    } else if (t.startsWith('\\')) {
      out.push(t.slice(1))
    } else if (t.startsWith('**')) out.push(<b key={`${key}-${i++}`}>{linkify(t.slice(2, -2), `${key}-b${i}`)}</b>)
    else if (t.startsWith('`')) {
      const code = t.slice(1, -1)
      const p = parseRef(code)
      // code that names something that opens (a file line, a transaction, a record, a finding) is a link
      out.push(
        opens(p) && p.type !== 'url' ? (
          <code key={`${key}-${i++}`} className="ref-link" title="open the source" {...pressable(() => openRef(p))}>
            {refLabel(p, code)}
          </code>
        ) : (
          <code key={`${key}-${i++}`}>{code}</code>
        ),
      )
    }
    else {
      const mm = /\[([^\]]+)\]\(([^)]+)\)/.exec(t)!
      out.push(
        <a key={`${key}-${i++}`} href={mm[2]} target="_blank" rel="noreferrer">
          {mm[1]}
        </a>,
      )
    }
    last = tokens[index].index + tokens[index][0].length
  }
  if (last < s.length) out.push(...linkify(s.slice(last), `${key}-e`))
  return out
}

/** An answer's blocks: a list goes on across the blank lines between its items (a "loose" list, as models write them),
 *  so that its items are numbered 1, 2, 3; an ordered list keeps the number it starts at. */
export function Markdown({ text }: { text: string }) {
  const lines = text.replace(/\r/g, '').split('\n')
  const blocks: ReactNode[] = []
  let list: { ordered: boolean; start: number; items: string[] } | null = null
  let para: string[] = []
  const flushPara = () => {
    if (para.length) blocks.push(<p key={`p${blocks.length}`}>{inline(para.join(' '), `p${blocks.length}`)}</p>)
    para = []
  }
  const flushList = () => {
    if (list) {
      const Tag = list.ordered ? 'ol' : 'ul'
      blocks.push(
        <Tag key={`l${blocks.length}`} start={list.ordered && list.start !== 1 ? list.start : undefined}>
          {list.items.map((it, i) => (
            <li key={i}>{inline(it, `l${blocks.length}-${i}`)}</li>
          ))}
        </Tag>,
      )
    }
    list = null
  }
  for (const raw of lines) {
    const line = raw.trimEnd()
    const h = /^(#{1,4})\s+(.*)/.exec(line)
    const ul = /^\s*[-*•]\s+(.*)/.exec(line)
    const ol = /^\s*(\d+)[.)]\s+(.*)/.exec(line)
    if (!line.trim()) {
      flushPara() // a list stays open: the next line says whether it goes on
    } else if (h) {
      flushPara()
      flushList()
      blocks.push(<h4 key={`h${blocks.length}`}>{inline(h[2], `h${blocks.length}`)}</h4>)
    } else if (ul || ol) {
      flushPara()
      const ordered = !ul
      if (!list || list.ordered !== ordered) {
        flushList()
        list = { ordered, start: ol ? Number(ol[1]) : 1, items: [] }
      }
      list.items.push(ul ? ul[1] : ol![2])
    } else if (list && /^\s{2,}/.test(raw)) {
      list.items[list.items.length - 1] += ' ' + line.trim()
    } else {
      flushList()
      para.push(line.trim())
    }
  }
  flushPara()
  flushList()
  return <>{blocks}</>
}
