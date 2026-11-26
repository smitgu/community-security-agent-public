import { describe, expect, it } from 'vitest'

import { byText } from '../src/decided'

describe('Who decided, in words', () => {
  it('says whose sign-in listed the demo’s sample organizations', () => {
    expect(byText({ code: "the demo's samples (samples.yaml)", listed_for: { sub: 's-1', name: 'Demo Person' } }))
      .toBe("Orrery: the demo's samples (samples.yaml), listed at the sign-in of Demo Person")
    expect(byText({ code: "the demo's samples (samples.yaml)" })).toBe("Orrery: the demo's samples (samples.yaml)")
  })

  it('says a restart in words', () => {
    expect(byText({ code: 'restart' })).toBe('Orrery, after a restart')
  })
})
