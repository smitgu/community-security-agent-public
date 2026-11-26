/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { Covered } from '../src/globe/covered'

// The scene's labels never draw over a window's text: the side panel's glass let "agent:single-ma…", "Postgresql" and
// "Pypdf shared records" show over its words on the trial. A label or tag whose box meets a window (anything glass: the
// top bar, the rail, the side panel, the detail card, the chat, the map key) is hidden, on a desktop and at 390 px.

function box(el: HTMLElement, r: { left: number; top: number; width: number; height: number }) {
  el.getBoundingClientRect = () =>
    ({ ...r, x: r.left, y: r.top, right: r.left + r.width, bottom: r.top + r.height, toJSON: () => r }) as DOMRect
}

function label(text: string, width: number, height = 26) {
  const el = document.createElement('div')
  el.className = 'glabel'
  el.textContent = text
  Object.defineProperty(el, 'offsetWidth', { value: width })
  Object.defineProperty(el, 'offsetHeight', { value: height })
  document.body.appendChild(el)
  return el
}

function windowAt(r: { left: number; top: number; width: number; height: number }) {
  const el = document.createElement('div')
  el.className = 'hud right glass'
  box(el, r)
  document.body.appendChild(el)
  return el
}

afterEach(() => {
  document.body.innerHTML = ''
})

describe('A scene label under a window is hidden', () => {
  it('on a desktop: under the side panel, and running into it from the left', () => {
    windowAt({ left: 1020, top: 80, width: 404, height: 756 }) // the side panel at 1440 × 900
    const covered = new Covered()
    expect(covered.hits(label('Postgresql', 80), 1040, 250)).toBe(true)
    expect(covered.hits(label('agent:single-maintainer-month…', 190), 930, 152)).toBe(true) // starts left of it
    expect(covered.hits(label('Binance', 60), 660, 222)).toBe(false) // on the open globe
    expect(covered.hits(label('Fastapi', 60), 860, 20)).toBe(false) // above the panel, under no window
  })

  it("measures a tag placed to the left of its node from its right edge", () => {
    windowAt({ left: 16, top: 80, width: 268, height: 600 }) // the rail
    const covered = new Covered()
    const tag = label('Rotate the key', 120)
    expect(covered.hits(tag, 390, 300, true)).toBe(true) // 270 → 390: its left part is over the rail
    expect(covered.hits(tag, 420, 300, true)).toBe(false)
  })

  it('at 390 px, under a sheet that takes the whole width', () => {
    windowAt({ left: 0, top: 380, width: 390, height: 464 })
    const covered = new Covered()
    expect(covered.hits(label('Lab trial', 70), 160, 520)).toBe(true)
    expect(covered.hits(label('Lab trial', 70), 160, 200)).toBe(false)
  })

  it('with no window open, every label may show', () => {
    expect(new Covered().hits(label('Circle', 50), 500, 300)).toBe(false)
  })
})

describe('The globe asks before it shows a label or a tag', () => {
  const globe = readFileSync(join(import.meta.dirname, '..', 'src', 'globe', 'Globe.ts'), 'utf8')
  it('in both places it places them', () => {
    expect(globe.match(/this\.covered\.hits\(/g)?.length).toBe(2)
  })
})
