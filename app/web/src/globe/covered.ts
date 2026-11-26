/** What the windows over the scene cover: the top bar, the rail, the side panel, the detail card, the chat, the map
 *  key, the toasts and the menus are all glass. A scene label or tag whose box meets one is hidden, so that no label
 *  draws over a window's text at any width (a window's glass lets the scene show through, never its words). */
const PANELS = '.glass'
const EVERY = 250 // how often, in ms, the windows' places are read again (they move when one opens, folds or scrolls)

type Rect = { left: number; top: number; right: number; bottom: number }

export class Covered {
  private rects: Rect[] = []
  private at = -Infinity
  private sizes = new WeakMap<HTMLElement, { text: string; w: number; h: number }>()

  /** Whether ``el``, placed with its top left at (``x``, ``top``) (its top right with ``fromRight``), meets a window. */
  hits(el: HTMLElement, x: number, top: number, fromRight = false, now = performance.now()): boolean {
    if (now - this.at > EVERY) {
      this.rects = [...document.querySelectorAll<HTMLElement>(PANELS)].map((p) => p.getBoundingClientRect())
        .filter((r) => r.width > 0 && r.height > 0)
      this.at = now
    }
    if (!this.rects.length) return false
    const { w, h } = this.size(el)
    const left = fromRight ? x - w : x
    return this.rects.some((r) => left < r.right && left + w > r.left && top < r.bottom && top + h > r.top)
  }

  /** The label's size, measured once for each text it shows. */
  private size(el: HTMLElement) {
    const text = el.textContent ?? ''
    let s = this.sizes.get(el)
    if (!s || s.text !== text) {
      s = { text, w: el.offsetWidth, h: el.offsetHeight }
      this.sizes.set(el, s)
    }
    return s
  }
}
