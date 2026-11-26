import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { VerifiedTag } from '../src/ui/Trusted'

const SINCE = '2026-10-01T00:00:00Z'
const NOT_LISTED = "Ashgrove Settlement is not on the community's trusted verifier list"

describe('What a published result is said to be', () => {
  it("calls a first-party result its provider's declaration, counted or not", () => {
    render(<VerifiedTag v={{ status: 'verified', since: SINCE, basis: 'its settlement log was reviewed', first_party: true }} />)
    const counted = screen.getByText('declaration · counted')
    expect(counted.title).toBe("Its provider's own declaration about what it operates or maintains (first party). Counted: its "
      + "provider is on the community's trusted verifier list for this target (since 2026-10-01): its settlement log was reviewed.")
    render(<VerifiedTag v={{ status: 'unverified', why: NOT_LISTED, first_party: true }} />)
    const not = screen.getByText('declaration · not on the list')
    expect(not.title).toMatch(new RegExp(`^Its provider's own declaration .*\\(first party\\)\\. ${NOT_LISTED}\\. Not counted: it does not answer the need`))
  })

  it('says verified only for a counted result of another party', () => {
    render(<VerifiedTag v={{ status: 'verified', since: SINCE, first_party: false }} />)
    // the relation is its provider's own word: what its profile named when it published
    expect(screen.getByText('verified').title).toBe("Counted: its provider is on the community's trusted verifier list for this target (since 2026-10-01). "
      + "Its provider's own profile did not name this target among what it operates or maintains when it published.")
    render(<VerifiedTag v={{ status: 'unverified', why: NOT_LISTED, first_party: false }} />)
    expect(screen.getByText('not on the list').title).toMatch(new RegExp(`^${NOT_LISTED}\\. Not counted: it does not answer the need`))
    expect(screen.queryByText(/declaration|unverified/)).toBeNull()
  })

  it('says when whether a result is first party was not recorded', () => {
    render(<VerifiedTag v={{ status: 'verified', since: SINCE, first_party: null }} />)
    expect(screen.getByText('verified').title).toMatch(/\. Whether its provider operates or maintains this target was not recorded \(published before Orrery 0\.3\.0\)\.$/)
    render(<VerifiedTag v={{ status: 'unverified', why: NOT_LISTED, first_party: null }} />)
    expect(screen.getByText('not on the list').title).toContain(
      'Whether its provider operates or maintains this target was not recorded (published before Orrery 0.3.0).')
  })
})
