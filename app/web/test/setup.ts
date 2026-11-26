import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'

// what jsdom does not have and the screens use: scrolling a card into view, and the live event stream (the scripted
// server sends no live events: what a test needs, it answers to the screens' requests)
Element.prototype.scrollIntoView = function () {}
Element.prototype.scrollTo = function () {} as typeof Element.prototype.scrollTo

class NoLiveEvents {
  onerror: (() => void) | null = null
  addEventListener() {}
  close() {}
}

beforeEach(() => {
  vi.stubGlobal('EventSource', NoLiveEvents)
  localStorage.clear()
  sessionStorage.clear()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})
