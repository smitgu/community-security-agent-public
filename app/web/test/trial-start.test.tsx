import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { useStore } from '../src/store'
import { Hero } from '../src/ui/Hero'
import { NowSection } from '../src/ui/Incidents'
import { LeftRail } from '../src/ui/LeftRail'

const INITIAL = useStore.getState()
const TRIAL = { banner: 'Local trial', status: [] }
const monitor = (error: string | null) =>
  ({ head: 1, lastBlockTime: 0, prices: {}, rpc: 'https://rpc.example', error, blocksSeen: 0, flowsSeen: 0, usdSeen: 0, uptime: 0, minFlowUsd: 0 }) as any

beforeEach(() => useStore.setState(INITIAL, true))
afterEach(cleanup)

describe('a local trial runs the same monitor as the connected app', () => {
  it('keeps the local trial label with the real threat and class counts on the start view', () => {
    useStore.setState({ installation: { trial: TRIAL } as any })
    const trial = render(<Hero />)
    expect(trial.container.querySelector('.eyebrow')?.textContent).toMatch(/^local trial · 0 threats · 0 incident classes mapped$/i)
    expect(trial.container.textContent).not.toMatch(/no outside sources/i)
    trial.unmount()

    useStore.setState({ installation: { trial: null } as any })
    const connected = render(<Hero />)
    expect(connected.container.querySelector('.eyebrow')?.textContent).toMatch(/live · 0 threats/)
  })

  it('RIGHT NOW follows the monitor status in a trial: watching, or the real error', () => {
    useStore.setState({ orgId: 'kairos-pay', installation: { trial: TRIAL } as any, incidents: { items: [], controls: null, drills: {} } })
    const waiting = render(<NowSection />)
    expect(waiting.container.querySelector('.nc-h')?.textContent).toContain('waiting for the chain monitor')
    expect(waiting.container.querySelector('.nc-h .dot.live')).toBeNull()
    waiting.unmount()

    useStore.setState({ status: { ...monitor(null), lastBlockTime: Math.floor(Date.now() / 1000) } })
    const idle = render(<NowSection />)
    expect(idle.container.querySelector('.nc-h')?.textContent).toContain('no open incident · watching the chain and the shared records')
    expect(idle.container.querySelector('.nc-h .dot.live')).toBeTruthy()
    expect(idle.container.textContent).not.toMatch(/does not watch|outside sources/)
    idle.unmount()

    useStore.setState({ status: monitor('rpc timeout') })
    const failing = render(<NowSection />)
    expect(failing.container.querySelector('.nc-h')?.textContent).toContain('the chain monitor reports an error: rpc timeout')
    expect(failing.container.textContent).not.toMatch(/watching the chain/)
    expect(failing.container.querySelector('.nc-h .dot.live')).toBeNull()
    failing.unmount()

    const incident = { id: 'i1', at: '', ts: Date.now() / 1000, event: { title: 'Bridge outflow' }, status: 'analyzing' }
    useStore.setState({ incidents: { items: [incident], controls: null, drills: {} } as any })
    render(<NowSection />)
    expect(screen.getByText('Bridge outflow')).toBeTruthy()
  })

  it('shows the chain rail figures in a trial and the real error when the monitor fails', () => {
    useStore.setState({ installation: { trial: TRIAL } as any, status: monitor(null) })
    const trial = render(<LeftRail />)
    expect(trial.container.querySelector('.stats')).toBeTruthy()
    expect(trial.container.querySelector('.chain-head')).toBeTruthy()
    expect(trial.container.querySelector('.layers')).toBeTruthy()
    expect(trial.container.textContent).not.toMatch(/chain read failing/)
    trial.unmount()

    useStore.setState({ status: monitor('rpc timeout') })
    const failing = render(<LeftRail />)
    expect(failing.container.querySelector('.chain-head .dot.bad')).toBeTruthy()
    expect(failing.container.querySelector('.chain-head')?.textContent).toContain('chain read failing: rpc timeout')
    failing.unmount()

    useStore.setState({ installation: { trial: null } as any, status: null })
    const connected = render(<LeftRail />)
    expect(connected.container.querySelector('.stats')).toBeTruthy()
  })
})
