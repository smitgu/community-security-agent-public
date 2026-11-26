import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { CHOKEPOINT, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

/** Two requests of the agent for one need (the same target), worded differently: a paraphrase. */
const PARAPHRASES = [
  { id: 'R1', target: CHOKEPOINT.target, question: 'What is the greatest amount that could be lost on the Across route?',
    public_question: 'What is the largest loss possible through the route?', evidence_needed: [], why: 'the limit is unknown' },
  { id: 'R2', target: CHOKEPOINT.target, question: 'How much value could leave by way of Across at worst?',
    public_question: 'What is the worst-case outflow through the route?', evidence_needed: [], why: 'the limit is unknown' },
]

describe('Use lists each information need once, as Share does', () => {
  it('shows two paraphrased requests for one need as one row with the text Share shows', async () => {
    serve({ agentRequests: PARAPHRASES })
    render(<App />)
    await screen.findByText('Information the agent asks for')
    const rows = Array.from(document.querySelectorAll('.agent-asks .ask'))
    expect(rows).toHaveLength(1)
    expect(rows[0].getAttribute('data-need')).toBe(CHOKEPOINT.id)
    const use = rows[0].textContent!.replace(/^\s*\?\s*/, '').trim()
    expect(use).toBe(CHOKEPOINT.title)
    // neither paraphrase is shown as a row of its own
    for (const r of PARAPHRASES) expect(screen.queryByText(r.question)).toBeNull()

    // Share's row for the same need reads the same words
    fireEvent.click(screen.getByRole('tab', { name: /^Share/ }))
    fireEvent.click(screen.getByRole('tab', { name: /^Sharing drafts/ }))
    const shareRow = await waitFor(() => {
      const el = screen.getByRole('button', { name: new RegExp(`information need for “${CHOKEPOINT.title}”`) })
      return el
    })
    expect(shareRow.querySelector('b')!.textContent).toBe(use)
  })
})
