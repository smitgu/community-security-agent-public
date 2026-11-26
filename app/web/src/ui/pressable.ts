import type { KeyboardEvent, MouseEvent } from 'react'

type Ev = MouseEvent<HTMLElement> | KeyboardEvent<HTMLElement>

/** What makes an element that is not a button act like one: it can be reached with Tab, is announced as a
 *  button, and opens with Enter or Space as well as with a click. Without ``fn`` it is plain (no pointer,
 *  no hover: the styles key both on role="button"). */
export function pressable(fn?: ((e: Ev) => void) | null | false | '' | 0, label?: string) {
  if (!fn) return {}
  return {
    role: 'button' as const,
    tabIndex: 0,
    ...(label ? { 'aria-label': label } : {}),
    onClick: (e: MouseEvent<HTMLElement>) => fn(e),
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      // only the element itself: Enter in a field or on a link inside it is that control's
      if (e.target !== e.currentTarget || (e.key !== 'Enter' && e.key !== ' ')) return
      e.preventDefault()
      fn(e)
    },
  }
}
