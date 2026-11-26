import { useSyncExternalStore } from 'react'

/** The layout the window has room for. From 1200 px wide, the windows sit around the globe as on a desktop
 *  (``wide``). Below that (``compact``), the top bar keeps the brand, the screens and a menu with the rest, and the
 *  side panels become full-width sheets, one at a time. Below 720 px (``phone``) the screens move into the menu
 *  too. The same widths are in compact.css. */
export type Layout = 'wide' | 'compact' | 'phone'

const COMPACT = '(width < 1200px)'
const PHONE = '(width < 720px)'

const query = (q: string) => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(q) : null)

export function layoutNow(): Layout {
  if (query(PHONE)?.matches) return 'phone'
  return query(COMPACT)?.matches ? 'compact' : 'wide'
}

function subscribe(changed: () => void) {
  const qs = [query(COMPACT), query(PHONE)].filter((q): q is MediaQueryList => !!q)
  for (const q of qs) q.addEventListener('change', changed)
  return () => {
    for (const q of qs) q.removeEventListener('change', changed)
  }
}

/** The layout now, followed as the window is resized or turned. */
export function useLayout(): Layout {
  return useSyncExternalStore(subscribe, layoutNow, () => 'wide')
}

/** How far back the camera stands to show what the desktop shows at ``distance``: a window taller than it is wide
 *  (a phone held upright) needs it further back, or the globe is cut at the sides. */
export function fitDistance(distance: number): number {
  if (typeof window === 'undefined' || layoutNow() === 'wide') return distance
  const aspect = window.innerWidth / Math.max(1, window.innerHeight)
  return Math.min(9, distance * Math.max(1, 0.75 / Math.max(0.3, aspect)))
}
