/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// What comes over what: the top bar's menus (the account, the model picker, a compact window's menu) open over the side
// panels and the conversation, which once covered the account menu where they met; the dialogs' scrim comes over the bar.
const read = (name: string) =>
  readFileSync(join(import.meta.dirname, '..', 'src', name), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')

/** Each rule's selectors and declarations, with the media query it is in ('' outside any). */
function rules(text: string, media = ''): { media: string; selectors: string[]; body: string }[] {
  const found: { media: string; selectors: string[]; body: string }[] = []
  for (let i = 0; i < text.length;) {
    const open = text.indexOf('{', i)
    if (open < 0) break
    let depth = 1
    let end = open + 1
    for (; depth && end < text.length; end++) depth += text[end] === '{' ? 1 : text[end] === '}' ? -1 : 0
    const prelude = text.slice(i, open).trim()
    const body = text.slice(open + 1, end - 1)
    if (prelude.startsWith('@media')) found.push(...rules(body, prelude))
    else if (!prelude.startsWith('@')) found.push({ media, selectors: prelude.split(',').map((x) => x.trim()), body })
    i = end
  }
  return found
}

const ALL = [...rules(read('styles.css')), ...rules(read('compact.css'))]

/** The z-index ``selector`` has on a wide window (no media query) or a compact one (also those below 1200 px). */
function z(selector: string, compact = false): number {
  const set = ALL.filter((r) => (!r.media || (compact && r.media.includes('width < 1200px'))) && r.selectors.includes(selector)
    && /z-index\s*:/.test(r.body))
  expect(set.length, `no z-index for ${selector}`).toBeGreaterThan(0)
  return Number(/z-index\s*:\s*(-?\d+)/.exec(set[set.length - 1].body)![1])
}

describe('The top bar comes over the panels and the conversation, under the dialogs', () => {
  for (const compact of [false, true]) {
    it(compact ? 'on a compact window' : 'on a wide window', () => {
      for (const under of ['.chat-dock', '.chat-fab', '.detail', '.hud', '.map-key'])
        expect(z('.topbar', compact), `${under} over the top bar`).toBeGreaterThan(z(under, compact))
      expect(z('.scrim', compact)).toBeGreaterThan(z('.topbar', compact))
    })
  }
})
