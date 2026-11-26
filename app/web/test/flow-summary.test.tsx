import { render } from '@testing-library/react'
import { beforeEach, expect, it } from 'vitest'
import { LeftRail } from '../src/ui/LeftRail'
import { useStore } from '../src/store'
import type { Flow } from '../src/types'

const INITIAL = useStore.getState()
beforeEach(() => useStore.setState(INITIAL, true))

it('an empty flow summary names the largest flow without a trailing separator', () => {
  useStore.setState({ flows: [] })
  const view = render(<LeftRail />)
  const largest = view.container.querySelectorAll('.stat')[2]
  expect(largest.querySelector('.v')?.textContent).toBe('—')
  expect(largest.querySelector('.k')?.textContent).toBe('largest')
})

it('a populated flow summary keeps the largest amount and its asset', () => {
  const flow: Flow = { id: 'flow', tx: '0x1', block: 1, ts: Date.now() / 1000, asset: 'USDC', amount: 25000,
    usd: 25000, from: '0x2', to: '0x3', src: 'source', dst: 'destination', srcLabeled: false, dstLabeled: false }
  useStore.setState({ flows: [flow] })
  const view = render(<LeftRail />)
  const largest = view.container.querySelectorAll('.stat')[2]
  expect(largest.querySelector('.v')?.textContent).not.toBe('—')
  expect(largest.querySelector('.k')?.textContent).toBe('largest · USDC')
})
