import { act } from '@testing-library/react'
import { vi } from 'vitest'

/** A live event stream the test drives: the screens listen to it as they listen to the server's (``api.stream``), and
 *  ``send`` hands every open stream one named event, as the server would. */
export class LiveEvents {
  static open: LiveEvents[] = []
  onerror: (() => void) | null = null
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>()

  url: string

  constructor(url: string) {
    this.url = url
    LiveEvents.open.push(this)
  }

  addEventListener(type: string, f: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), f])
  }

  close() {
    LiveEvents.open = LiveEvents.open.filter((x) => x !== this)
  }

  /** Every open stream gets the event ``type`` with ``data``, as the server sends it. */
  static async send(type: string, data: unknown) {
    await act(async () => {
      for (const es of LiveEvents.open)
        for (const f of es.listeners.get(type) ?? []) f({ data: JSON.stringify(data) } as MessageEvent)
    })
  }
}

/** The page's live stream is the test's own (``LiveEvents``) from here on. */
export function liveEvents() {
  LiveEvents.open = []
  vi.stubGlobal('EventSource', LiveEvents)
}
