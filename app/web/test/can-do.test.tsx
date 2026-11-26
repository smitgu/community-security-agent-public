import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { useStore } from '../src/store'
import { NowSection, type Control } from '../src/ui/Incidents'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

const control = (id: string, missing: string[], time_to_effect?: string): Control =>
  ({ id, name: `Control ${id}`, missing, time_to_effect })

function show(controls: Control[]) {
  useStore.setState({ orgId: 'kairos-pay', incidents: { items: [], controls: { controls } } as any })
  render(<NowSection />)
  return document.querySelector('.nc-ready')?.textContent ?? ''
}

describe('Right now: the response controls on record', () => {
  it('never calls a control that still misses details ready to run, nor promises minutes it does not state', () => {
    const said = show([control('a', ['who approves'], 'within 4 hours'), control('b', ['the exact command', 'where']),
      control('c', ['as whom'], 'unknown')])
    expect(said).not.toMatch(/ready to run/)
    expect(said).not.toMatch(/in minutes/)
    expect(said).toMatch(/3 response controls on record · none can run yet: 4 details still missing/)
  })

  it('counts as ready only the controls whose files give every detail', () => {
    const said = show([control('a', [], 'within 5 minutes'), control('b', []), control('c', ['who approves'])])
    expect(said).toMatch(/2 of 3 response controls ready to run · 1 detail still missing before the other can run/)
    expect(screen.getByText(/Control a · within 5 minutes/)).toBeTruthy()
  })
})
