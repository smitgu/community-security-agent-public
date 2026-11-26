import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { ANA, ANSWERED_TASK, CHOKEPOINT, FUND_RULE, NEED_DRAFT, NEED_JOINS, NOT_PARSED, NOT_READ, RESULT_ID, SESSION, TASK, TEST_PLATFORM, approval, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

const tab = (name: RegExp) => screen.getByRole('tab', { name })
const card = (id: string) => {
  const el = document.getElementById(id)
  if (!el) throw new Error(`no element #${id}`)
  return el
}

/** The app, signed in as Ana for Kairos Pay, once its analysis is on screen. */
async function start() {
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
}

/** What was posted to the server, in order, as "path body". */
const posted = (srv: ReturnType<typeof serve>) => srv.changes().map((c) => `${c.method} ${c.path}`)

describe('Use and Share', () => {
  it('says when the organization’s work no person starts is stopped, why, and that no person stands in for it', async () => {
    const srv = serve({ stopped: true })
    await start()
    const notice = screen.getByText('Work no person starts is stopped').closest('div') as HTMLElement
    expect(within(notice).getByText(/revoked the delegation of service:kairos-pay\/orrery/)).toBeTruthy()
    expect(within(notice).getByText(/nothing acts\s+as a person in its place/)).toBeTruthy()
    expect(within(notice).getByRole('link', { name: `${TEST_PLATFORM}'s Organization panel` }).getAttribute('href')).toContain('organization=kairos-pay')
    // the account menu says the same, and offers no way to let the organization's work act as this person
    fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
    expect(screen.getByText('Work no person starts')).toBeTruthy()
    expect(screen.queryByText(/revoke/i, { selector: 'button' })).toBeNull()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('tells an administrator of the organization once what they do, with the panel as a plain link', async () => {
    serve({ stopped: true, organizationAdmin: true })
    await start()
    fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
    const menu = screen.getByText('Work no person starts').nextElementSibling as HTMLElement
    expect(menu.textContent!.match(/turn it on/g)).toHaveLength(1)
    expect(menu.textContent).not.toMatch(/Its administrators enable it|for the organization:|\(Services\)\./)
    expect(within(menu).getByRole('link', { name: `Open ${TEST_PLATFORM}'s Organization panel` }).getAttribute('href'))
      .toContain('organization=kairos-pay')
  })

  it('tells a member in one quiet sentence that Orrery’s own work is off and who can turn it on, never how', async () => {
    const srv = serve({ stopped: true, member: true })
    await start()
    expect(document.body.textContent).toContain(`1 file in ${TEST_PLATFORM}`) // one file, said as one
    const said = screen.getByText(/Orrery's own work for Kairos Pay/, { selector: 'p' })
    expect(said.className).toBe('mp-quiet')
    expect(said.textContent).toContain(`an administrator can turn it on in ${TEST_PLATFORM}'s Organization panel`)
    expect(screen.queryByText('Work no person starts is stopped')).toBeNull()
    expect(document.querySelector('.mp-err')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
    expect(screen.getByText("Orrery's own work")).toBeTruthy()
    expect(screen.queryByText('Work no person starts')).toBeNull()
    for (const what of [/service-identity create/, /setup_identity/, /secret file/, /service:kairos-pay/])
      expect(document.body.textContent).not.toMatch(what)
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('says that the files could not be read, to an administrator once and with no time that passes unread', async () => {
    const srv = serve({ stopped: true, unread: 'stopped', platformName: 'Team platform' })
    await start()
    const unread = screen.getByText('Your files could not be read from Team platform').closest('div') as HTMLElement
    expect(unread.textContent).toContain('while work no person starts is stopped')
    expect(unread.textContent).toContain('Orrery reads them again once that work acts again')
    expect(unread.textContent).not.toMatch(/revoked the delegation|again at/) // the notice above says why, once
    const stopped = screen.getByText('Work no person starts is stopped').closest('div') as HTMLElement
    expect(within(stopped).getByRole('link', { name: "Team platform's Organization panel" })).toBeTruthy()
    expect(srv.unknown).toEqual([])
  })

  it('tells a member nothing more of the files than the quiet sentence while the work is off', async () => {
    serve({ stopped: true, member: true, unread: 'stopped' })
    await start()
    expect(screen.queryByText(`Your files could not be read from ${TEST_PLATFORM}`)).toBeNull()
    expect(document.querySelector('.mp-err')).toBeNull()
  })

  it('tells a member when the files are read again after the backend failed, with a plain explanation', async () => {
    serve({ member: true, unread: 'unavailable' })
    await start()
    const unread = screen.getByText(`Your files could not be read from ${TEST_PLATFORM}`).closest('div') as HTMLElement
    expect(unread.textContent).toContain(`${TEST_PLATFORM}. New advisories`)
    expect(unread.textContent).toContain('Orrery reads them again at')
    expect(unread.textContent).not.toMatch(/503|storage_service/)
  })

  it('shows the file retry even without a platform name', async () => {
    serve({ member: true, unread: 'unavailable', platformName: null })
    await start()
    const unread = screen.getByText('Your files could not be read').closest('div') as HTMLElement
    expect(unread.textContent).toContain('Orrery reads them again at')
  })

  it('shows when the background work status became unknown and what the last check reported', async () => {
    const srv = serve({ unanswered: true })
    await start()
    const notice = screen.getByText('No answer about work no person starts').closest('div') as HTMLElement
    expect(within(notice).getByText(/HTTP 503, no JSON/)).toBeTruthy()
    expect(within(notice).getByText(/Whether it may act is not known yet/)).toBeTruthy()
    expect(within(notice).getByText(/nothing acts as a person in its place/)).toBeTruthy()
    expect(screen.queryByText('Work no person starts is stopped')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
    expect(screen.getByText(/did not answer when Orrery last asked/)).toBeTruthy()
    expect(screen.queryByText(new RegExp(`once\\s+${TEST_PLATFORM} admits it`))).toBeNull()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('says which of the organization’s documents its agents do not read, and why, there and in the file viewer', async () => {
    const srv = serve({ notRead: true })
    await start()
    const notice = screen.getByText(/One of your documents is\s+left out of what your\s+agents read/).closest('div') as HTMLElement
    expect(within(notice).getByText(/analysis, chat and matching go without it/)).toBeTruthy()
    expect(within(notice).getByText(/cannot be read whole/).textContent).toContain('add a text version instead')
    fireEvent.click(within(notice).getByText(NOT_READ.path))
    const viewer = (await screen.findByText('Left out of what your agents read')).closest('div') as HTMLElement
    expect(viewer.textContent).toContain(NOT_READ.why)
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('says which of the organization’s manifests, lockfiles and Compose files could not be parsed, and why', async () => {
    const srv = serve({ notParsed: true })
    await start()
    const notice = screen.getByText(/One of your manifests, lockfiles or Compose files\s+could not be parsed/).closest('div') as HTMLElement
    expect(within(notice).getByText(/new advisories are matched without the packages and containers/)).toBeTruthy()
    expect(within(notice).getByText(NOT_PARSED.file).parentElement?.textContent).toBe(`${NOT_PARSED.file}: ${NOT_PARSED.why}`)
    fireEvent.click(within(notice).getByText(NOT_PARSED.file))
    expect(await screen.findByText(/node_modules\/lodash/)).toBeTruthy()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('says nothing of the kind while that work acts as the organization’s service identity', async () => {
    serve()
    await start()
    expect(screen.queryByText('Work no person starts is stopped')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
    expect(screen.getByText('service:kairos-pay/orrery')).toBeTruthy()
  })

  it('says when a published draft’s recipients may not all have been told, and tells them when a member asks', async () => {
    const srv = serve({ undelivered: true })
    await start()
    fireEvent.click(tab(/^Share/))
    const shared = await waitFor(() => card('share-s3'))
    // why, the attempts by itself, and when the next one comes
    expect(within(shared).getAllByText(/its recipients may not all have been told/).length).toBeGreaterThan(0)
    expect(within(shared).getByText(/Told again by itself at .* \(attempt 3 of 5\)/)).toBeTruthy()
    fireEvent.click(within(shared).getByRole('button', { name: /Tell its recipients now/ }))
    await waitFor(() => expect(posted(srv)).toEqual(['POST /api/orgs/kairos-pay/shares/s3/deliver']))
    await waitFor(() => expect(within(card('share-s3')).queryByText(/may not all have been told/)).toBeNull())
    expect(screen.getByText(/Its recipients were told · reached 2 organization\(s\)/)).toBeTruthy()
    expect(within(card('share-s3')).getByText(/Its recipients were told by Ana Member/)).toBeTruthy()
    expect(srv.unknown).toEqual([])
  })

  it('says when a result posted directly did not reach all its recipients, and the same button tells them', async () => {
    const srv = serve({ provider: true, undeliveredResult: true })
    await start()
    fireEvent.click(tab(/^Share/))
    fireEvent.click(tab(/^Contributions to Needs/))
    fireEvent.click(await screen.findByRole('button', { name: /^Your findings/ }))
    const note = await screen.findByText(/its recipients may not all have been told/)
    expect(note.textContent).toMatch(/5 attempt\(s\) failed: it is not tried again by itself/)
    fireEvent.click(within(note.closest('.delivery-note') as HTMLElement).getByRole('button', { name: /Tell its recipients now/ }))
    await waitFor(() => expect(posted(srv)).toEqual([
      `POST /api/verifiers/org-kairos-pay/findings/${encodeURIComponent(RESULT_ID)}/deliver`]))
    await waitFor(() => expect(screen.queryByText(/may not all have been told/)).toBeNull())
    expect(screen.getByText(/Its recipients were told by Ana Member/)).toBeTruthy()
    expect(srv.unknown).toEqual([])
  })

  it('opens a draft in Share with its original context, and a chokepoint in its need preparation, each with the way back', async () => {
    const srv = serve()
    await start()
    expect(tab(/^Use/).getAttribute('aria-selected')).toBe('true')
    // Use shows the drafts waiting in Share; the drafts themselves are not reviewed or published here
    expect(screen.queryByRole('button', { name: /Approve & share/ })).toBeNull()

    // the incident's title is read from the incident as it is stored, not from what the draft recorded
    useStore.getState().set({ incidents: { items: [{ id: 'i1', ts: Date.now() / 1000, at: '2026-10-15T00:00:00Z', status: 'ready',
      event: { title: 'Outflow at Across' } }], controls: null, drills: {} } } as any)
    fireEvent.click(screen.getByRole('button', { name: 'Review “Abnormal outflow at Across” in Share' }))
    expect(tab(/^Share/).getAttribute('aria-selected')).toBe('true')
    expect(tab(/^Sharing drafts/).getAttribute('aria-selected')).toBe('true')
    // the draft is open with what it comes from, and with what will actually be shared
    const s1 = card('share-s1')
    expect(within(s1).getByText('Abnormal outflow at Across: what others can check')).toBeTruthy()
    expect(within(s1).getByTitle('opens the incident it comes from, in Use')).toBeTruthy()
    await within(s1).findByText('What will actually be shared · TLP:GREEN')
    expect(within(card('share-s2')).queryByText('Advisory: facilitator replay: what others can check')).toBeNull() // not opened
    expect(screen.getByText(/Opened from the incident “Outflow at Across” in Use/)).toBeTruthy()

    fireEvent.click(screen.getByText('← back'))
    expect(useStore.getState().mode).toBe('use')
    expect(useStore.getState().incidentOpen).toBe('i1')

    // a gap of the analysis leads to its need preparation in Share, carrying the chokepoint
    useStore.getState().set({ incidentOpen: null })
    const usePanel = screen.getByRole('button', { name: /^Priorities/ }).closest('.tabs') as HTMLElement
    fireEvent.click(within(usePanel).getByRole('button', { name: /^Chokepoints/ }))
    fireEvent.click(screen.getByText(CHOKEPOINT.question, { selector: '.q' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Prepare the information need in Share →' }))
    expect(tab(/^Share/).getAttribute('aria-selected')).toBe('true')
    const prep = card(`need-${CHOKEPOINT.id}`)
    expect(within(prep).getByText(CHOKEPOINT.title)).toBeTruthy()
    await within(prep).findByText(NEED_DRAFT.title) // what would be disclosed, drafted from the analysis
    // The prepared view shows replacements for the chosen TLP and explains the placeholders.
    expect(within(prep).getAllByText('[[NAME:1]]').length).toBeGreaterThan(0)
    expect(within(prep).getByText(/an Across route/)).toBeTruthy()
    expect(within(prep).getByRole('button', { name: /Disclose this need/ })).toBeTruthy()
    expect(screen.getByText(new RegExp(`Opened from the chokepoint “${CHOKEPOINT.title}” in Use`))).toBeTruthy()
    fireEvent.click(screen.getByText('← back'))
    expect(useStore.getState().mode).toBe('use')
    expect(useStore.getState().selection).toEqual({ kind: 'chokepoint', id: CHOKEPOINT.id })

    // preparing is not publishing: the only change asked of the server is the need's draft, for the TLP shown
    expect(posted(srv)).toEqual([`POST /api/orgs/kairos-pay/need-draft`])
    expect(srv.changes()[0].body).toEqual({ chokepoint_id: CHOKEPOINT.id, tlp: 'GREEN' })
    expect(srv.unknown).toEqual([])
  })

  it("opens a conversation's request in the same Share review, on its exact target, and its approval decides that request", async () => {
    const srv = serve({
      chats: {
        'org:kairos-pay': [{
          id: 't1', question: 'Tell the others and ask about Across', status: 'done', answer: 'Prepared for your review.',
          approvals: [
            approval('a1', 'publish_share', { share: 's1', digest: 'prepared-1' }, 'Publish “Abnormal outflow at Across” as TLP:GREEN'),
            approval('a2', 'publish_share', { share: 's2', digest: 'prepared-2' }, 'Publish “Advisory: facilitator replay” as TLP:AMBER'),
            approval('a3', 'disclose_need', { chokepoint: CHOKEPOINT.id, tlp: 'AMBER' }, 'Disclose the need for CP:across as TLP:AMBER'),
          ],
        }],
      },
    })
    await start()
    fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
    const request = async (summary: string) => (await screen.findByText(summary)).closest('.approval') as HTMLElement
    // the chat offers no one-click publication: it opens the review
    const a2 = await request('Publish “Advisory: facilitator replay” as TLP:AMBER')
    expect(within(a2).queryByRole('button', { name: /^Approve/ })).toBeNull()
    fireEvent.click(within(a2).getByRole('button', { name: 'Review in Share →' }))

    expect(tab(/^Share/).getAttribute('aria-selected')).toBe('true')
    const s2 = card('share-s2')
    expect(within(s2).getByRole('note', { name: 'Request from the conversation' }).textContent).toContain('facilitator replay')
    expect(within(card('share-s1')).queryByRole('note')).toBeNull() // the other draft is not the request's
    await within(s2).findByText('What will actually be shared · TLP:GREEN')
    // the preview shown here is not the one the agent prepared: said, and approving publishes what is shown
    expect(within(s2).getByText(/changed since the request was prepared/)).toBeTruthy()
    fireEvent.click(within(s2).getByRole('button', { name: /Approve & share/ }))
    await waitFor(() => expect(posted(srv)).toContain('POST /api/chat/approve'))
    const approved = srv.changes().find((c) => c.path === '/api/chat/approve')!
    expect(approved.body).toEqual({ key: 'org:kairos-pay', conversation: 'fixture-org:kairos-pay', turn: 't1', approval: 'a2', decision: 'approve',
      confirm: { target: 's2', digest: 'dg-s2', contribution: { type: 'own-analysis' } } })
    await waitFor(() => expect(within(card('share-s2')).queryByRole('note')).toBeNull()) // decided: no request is left
    expect(posted(srv).some((p) => p.endsWith('/publish'))).toBe(false) // only through the request

    // the way back is the conversation, in Use
    fireEvent.click(screen.getByText('← back'))
    expect(useStore.getState().mode).toBe('use')
    expect(useStore.getState().chatOpen).toBe(true)

    // a need the conversation asked to disclose opens its preparation with the TLP it proposed
    fireEvent.click(within(await request('Disclose the need for CP:across as TLP:AMBER')).getByRole('button', { name: 'Review in Share →' }))
    const prep = card(`need-${CHOKEPOINT.id}`)
    await within(prep).findByText(NEED_DRAFT.title)
    expect((within(prep).getByLabelText('TLP of the need') as HTMLSelectElement).value).toBe('AMBER')
    fireEvent.click(within(prep).getByLabelText('anonymous')) // signed, by the approver's choice
    fireEvent.click(within(prep).getByRole('button', { name: /Disclose this need/ }))
    await waitFor(() => expect(srv.changes().filter((c) => c.path === '/api/chat/approve')).toHaveLength(2))
    expect(srv.changes().filter((c) => c.path === '/api/chat/approve')[1].body).toEqual({
      key: 'org:kairos-pay', conversation: 'fixture-org:kairos-pay', turn: 't1', approval: 'a3', decision: 'approve',
      confirm: { target: CHOKEPOINT.id, tlp: 'AMBER', digest: 'need-dg-AMBER', include_band: true, anonymous: false },
    })
    expect(posted(srv)).not.toContain('POST /api/orgs/kairos-pay/disclose')

    // declining from the review sends the decline only
    fireEvent.click(screen.getByText('← back'))
    fireEvent.click(within(await request('Publish “Abnormal outflow at Across” as TLP:GREEN')).getByRole('button', { name: 'Review in Share →' }))
    fireEvent.click(within(card('share-s1')).getByRole('button', { name: /Decline the request/ }))
    await waitFor(() => expect(srv.changes().filter((c) => c.path === '/api/chat/approve')).toHaveLength(3))
    expect(srv.changes().at(-1)!.body).toEqual({ key: 'org:kairos-pay', conversation: 'fixture-org:kairos-pay', turn: 't1', approval: 'a1', decision: 'decline' })
    expect(srv.unknown).toEqual([])
  })

  it("opens a provider's request to claim a need on that need, and Claim decides the request", async () => {
    const srv = serve({
      provider: true,
      chats: {
        'verifier:org-kairos-pay': [{
          id: 'p1', question: 'Claim the Across need', status: 'done', answer: 'Prepared.',
          approvals: [
            approval('c1', 'claim_need', { need: 'n-1' }, 'Tell the community you are working on n-1'),
            {
              ...approval('r1', 'publish_result', { need: 'n-1', commitments: [], draft: { title: 'Route bound', result: 'partial', tlp: 'GREEN',
                summary: 'The route limit is [[NAME:1]] per day.', share: [{ what: 'the limit', answers: 'the bound' }], keep_private: [] } },
              'Publish the result for n-1 (partial, TLP:GREEN)'),
              // the result as it would leave, with what is internal replaced
              outgoing: { view: { summary: 'The route limit is $250k per day.' }, replacements: [] },
              checked: { share: [{ ref: 'README.md:3', ok: true }], evidence: [] },
              unfound: 0,
            },
          ],
        }],
      },
    })
    await start()
    fireEvent.click(tab(/^Share/))
    fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
    const c1 = (await screen.findByText('Tell the community you are working on n-1')).closest('.approval') as HTMLElement
    fireEvent.click(within(c1).getByRole('button', { name: 'Review in Share →' }))
    expect(tab(/^Contributions to Needs/).getAttribute('aria-selected')).toBe('true')
    const need = await screen.findByRole('heading', { name: TASK.need.title })
    const detail = need.closest('.detail') as HTMLElement
    expect(within(detail).getByRole('note', { name: 'Request from the conversation' })).toBeTruthy()
    fireEvent.click(within(detail).getByRole('button', { name: 'Claim task' }))
    await waitFor(() => expect(posted(srv)).toContain('POST /api/chat/approve'))
    expect(srv.changes().find((c) => c.path === '/api/chat/approve')!.body).toEqual({
      key: 'verifier:org-kairos-pay', conversation: 'fixture-verifier:org-kairos-pay', turn: 'p1', approval: 'c1', decision: 'approve', confirm: { target: 'n-1' },
    })
    expect(posted(srv)).not.toContain('POST /api/community/needs/n-1/claim')

    // a drafted result opens with the text as it would leave, editable, and Publish result decides the request
    fireEvent.click(screen.getByText('← back'))
    const r1 = (await screen.findByText('Publish the result for n-1 (partial, TLP:GREEN)')).closest('.approval') as HTMLElement
    fireEvent.click(within(r1).getByRole('button', { name: 'Review in Share →' }))
    const card2 = (await screen.findByRole('heading', { name: TASK.need.title })).closest('.detail') as HTMLElement
    const summary = within(card2).getByDisplayValue('The route limit is $250k per day.') as HTMLTextAreaElement
    fireEvent.change(summary, { target: { value: 'The route limit is $250k per day, at block 1.' } })
    expect(within(card2).getByRole('button', { name: /Draft from our files/ })).toHaveProperty('disabled', true)
    fireEvent.click(within(card2).getByRole('button', { name: /Publish result/ }))
    fireEvent.click(within(card2).getByRole('button', { name: 'Confirm: publish' })) // after its confirm step
    await waitFor(() => expect(srv.changes().filter((c) => c.path === '/api/chat/approve')).toHaveLength(2))
    const published = srv.changes().filter((c) => c.path === '/api/chat/approve')[1].body
    expect(published).toMatchObject({ approval: 'r1', decision: 'approve', confirm: { target: 'n-1',
      finding: { need_id: 'n-1', result: 'partial', tlp: 'GREEN', summary: 'The route limit is $250k per day, at block 1.' } } })
    expect(posted(srv)).not.toContain('POST /api/community/findings')
    expect(srv.unknown).toEqual([])
  })

  it('lets an organization without a provider profile share: its drafts are reviewed and published in Share', async () => {
    const srv = serve() // Kairos Pay's profile names nothing it operates, maintains or can verify
    await start()
    fireEvent.click(tab(/^Share/))
    fireEvent.click(tab(/^Contributions to Needs/))
    expect(screen.getByText(/names none yet/)).toBeTruthy()
    expect(screen.getByRole('button', { name: /Draft the profile from your files/ })).toBeTruthy()

    fireEvent.click(tab(/^Sharing drafts/))
    const s1 = card('share-s1')
    fireEvent.click(within(s1).getByText('Abnormal outflow at Across'))
    await within(s1).findByText('What will actually be shared · TLP:GREEN')
    fireEvent.click(within(s1).getByRole('button', { name: /Approve & share/ }))
    await waitFor(() => expect(posted(srv)).toEqual(['POST /api/orgs/kairos-pay/shares/s1/publish']))
    // exactly the preview shown, recorded as its approver chose (sharing from its own risk analysis unless chosen otherwise)
    expect(srv.changes()[0].body).toEqual({ digest: 'dg-s1', contribution: { type: 'own-analysis' } })
    // and the need preparation is there too: a TLP chosen there prepares it again, and disclosing it publishes exactly
    // what was shown for that TLP (its digest)
    fireEvent.click(screen.getByRole('button', { name: `Prepare the information need for “${CHOKEPOINT.title}”` }))
    const prep = card(`need-${CHOKEPOINT.id}`)
    await within(prep).findByText(NEED_DRAFT.title)
    // what disclosing it is recorded as, under the fund's provisional rule: no need carries a share of the fund
    expect(within(prep).getByText(/sharing from your own risk analysis/)).toBeTruthy()
    expect(within(prep).getByText(/^Provisional rule:/)).toBeTruthy()
    expect(within(prep).queryByText(/USDC|sponsor|funding/i)).toBeNull() // its exposure band is in dollars: what is at stake
    fireEvent.change(within(prep).getByLabelText('TLP of the need'), { target: { value: 'AMBER' } })
    await within(prep).findByText('Would be shared · TLP:AMBER')
    fireEvent.click(within(prep).getByRole('button', { name: /Disclose this need/ }))
    await waitFor(() => expect(posted(srv)).toContain('POST /api/orgs/kairos-pay/disclose'))
    expect(srv.changes().filter((c) => c.path.endsWith('/need-draft')).map((c) => c.body.tlp)).toEqual(['GREEN', 'AMBER'])
    expect(srv.changes().find((c) => c.path.endsWith('/disclose'))!.body).toEqual({
      chokepoint_id: CHOKEPOINT.id, tlp: 'AMBER', digest: 'need-dg-AMBER', include_band: true, anonymous: true })
    expect(srv.unknown).toEqual([])
  })

  /** The need preparation of the chokepoint, open in Share. */
  const prepareNeed = async () => {
    fireEvent.click(tab(/^Share/))
    fireEvent.click(tab(/^Sharing drafts/))
    fireEvent.click(screen.getByRole('button', { name: `Prepare the information need for “${CHOKEPOINT.title}”` }))
    const prep = card(`need-${CHOKEPOINT.id}`)
    await within(prep).findByText(NEED_DRAFT.title)
    return prep
  }

  it('says, when a disclosure joins a need, that its own words are not published and what those it reaches read', async () => {
    const srv = serve({ needJoins: NEED_JOINS })
    await start()
    const prep = await prepareNeed()
    // what those it reaches read: the need as it is, in its first asker's words
    expect(within(prep).getByText(`Your signal joins this need · TLP:${NEED_JOINS.tlp}`)).toBeTruthy()
    expect(within(prep).getByText(NEED_JOINS.title)).toBeTruthy()
    expect(within(prep).getByText(NEED_JOINS.question)).toBeTruthy()
    expect(within(prep).getByText(/already hold this requirement/)).toBeTruthy()
    // its own words are there to compare, and never said to leave
    expect(within(prep).getByText('Your wording · not published')).toBeTruthy()
    expect(within(prep).queryByText(/^Would be shared/)).toBeNull()
    expect(within(prep).queryByText(/^Replaced before it leaves/)).toBeNull()
    expect(within(prep).queryByText(/market|price|buyer|seller|demand|reward/i)).toBeNull()
    expect(within(prep).queryByRole('button', { name: /Disclose this need/ })).toBeNull()
    fireEvent.click(within(prep).getByRole('button', { name: /Add our signal to this need/ }))
    await waitFor(() => expect(posted(srv)).toContain('POST /api/orgs/kairos-pay/disclose'))
    expect(srv.changes().find((c) => c.path.endsWith('/disclose'))!.body).toEqual({
      chokepoint_id: CHOKEPOINT.id, tlp: 'GREEN', digest: `need-dg-GREEN-joins-${NEED_JOINS.id}`, include_band: true, anonymous: true })
    expect(srv.unknown).toEqual([])
  })

  it('marks the fixed text in a mock information-need preview', async () => {
    const srv = serve()
    const fetchFromTrial = globalThis.fetch
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
      const response = await fetchFromTrial(input, init)
      const { pathname } = new URL(String(input), 'http://orrery.test')
      if (pathname !== '/api/orgs/kairos-pay/need-draft') return response
      const draft = await response.json()
      return { ...response, json: async () => ({ ...draft, llm: 'mock' }) }
    })
    await start()
    const prep = await prepareNeed()
    expect(prep.firstElementChild?.textContent).toBe('MOCK · fixed text, not an analysis')
    expect(srv.unknown).toEqual([])
  })

  it('says what a disclosure reaches when its need keeps a stricter TLP than the one chosen', async () => {
    serve({ needJoins: NEED_JOINS })
    await start()
    const prep = await prepareNeed()
    // GREEN is chosen here; the need it joins stays at the strictest any asker chose
    expect((within(prep).getByLabelText('TLP of the need') as HTMLSelectElement).value).toBe('GREEN')
    expect(within(prep).getByText(/keeps the strictest TLP any asker chose/)).toBeTruthy()
  })

  it('opens a need of its own, in its own words, when no need it may see is joined', async () => {
    serve()
    await start()
    const prep = await prepareNeed()
    expect(within(prep).getByText('Would be shared · TLP:GREEN')).toBeTruthy()
    expect(within(prep).getByText(/Opens a new need/)).toBeTruthy()
    expect(within(prep).queryByText(/not published/)).toBeNull()
    expect(within(prep).getByRole('button', { name: /Disclose this need/ })).toBeTruthy()
  })

  it('prepares the need again when the server says what was reviewed no longer holds, and discloses only what is shown', async () => {
    let joins: typeof NEED_JOINS | null = null
    const srv = serve({ needChanged: true, needJoins: () => joins })
    await start()
    const prep = await prepareNeed()
    expect(within(prep).getByRole('button', { name: /Disclose this need/ })).toBeTruthy()
    joins = NEED_JOINS // a need it may see opened meanwhile
    fireEvent.click(within(prep).getByRole('button', { name: /Disclose this need/ }))
    await screen.findByText(/review it again/)
    await within(prep).findByText('Your wording · not published')
    fireEvent.click(within(prep).getByRole('button', { name: /Add our signal to this need/ }))
    await waitFor(() => expect(srv.changes().filter((c) => c.path.endsWith('/disclose'))).toHaveLength(2))
    expect(srv.changes().filter((c) => c.path.endsWith('/disclose'))[1].body.digest).toBe(`need-dg-GREEN-joins-${NEED_JOINS.id}`)
    expect(srv.changes().filter((c) => c.path.endsWith('/need-draft'))).toHaveLength(2)
  })

  it("says in Use's Can do that no capabilities are on record before they are read", async () => {
    serve()
    await start()
    fireEvent.click(screen.getByRole('button', { name: /^Can do/ }))
    expect(await screen.findByText(/No response capabilities on record yet/)).toBeTruthy()
  })

  it('switching tabs never publishes, nor changes the organization acted for or what the person may do', async () => {
    const srv = serve({ provider: true })
    await start()
    const before = useStore.getState().auth
    const href = window.location.href
    for (const t of [/^Share/, /^Contributions to Needs/, /^Sharing drafts/, /^Use/, /^Share/, /^Use/]) {
      fireEvent.click(tab(t))
      expect(tab(t).getAttribute('aria-selected')).toBe('true')
    }
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy() // Use's own panel is back
    expect(srv.changes()).toEqual([]) // nothing was asked to change: no publication, no disclosure, no sign-in
    expect(useStore.getState().auth).toBe(before)
    expect(useStore.getState().auth?.org).toBe(SESSION.org)
    expect(window.location.href).toBe(href)
    expect(srv.calls.filter((c) => c.path === '/api/auth/session')).toHaveLength(1)
    expect(screen.getByText(ANA.name)).toBeTruthy()
    expect(srv.unknown).toEqual([])
  })
})

describe('The verification fund on the Share screen', () => {
  it('lists each need a provider can answer by who needs it, with no share of a fund, and a need another answered after the open ones', async () => {
    const srv = serve({ provider: true, answered: true })
    await start()
    fireEvent.click(tab(/^Share/))
    fireEvent.click(tab(/^Contributions to Needs/))
    const open = (await screen.findByText(TASK.need.title)).closest('.task') as HTMLElement
    const answered = screen.getByText(ANSWERED_TASK.need.title).closest('.task') as HTMLElement
    expect(open.compareDocumentPosition(answered) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(open).getByText('2 institution(s) · 0 supervisor(s) · strongest band $1M–$10M · 1 provider(s) could answer')).toBeTruthy()
    expect(within(answered).getByText('Answered by a counted result. Yours, if counted, is recorded as a verification contribution too.')).toBeTruthy()
    for (const t of [open, answered]) expect(t.textContent).not.toMatch(/%|priority/i) // no need carries a share
    expect(screen.getByText(/^Listed by how many organizations ask, then the oldest\./)).toBeTruthy()
    expect(screen.getByText(/^A counted result is recorded as a contribution: verifying another organization's risk, when another organization asked the need, once per provider and need\./)).toBeTruthy()
    expect(screen.getAllByText(FUND_RULE.text).length).toBeGreaterThan(0)
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('shows an organization its own contributions and share of the quarter under the provisional rule', async () => {
    const srv = serve()
    await start()
    fireEvent.click(tab(/^Share/))
    const box = await screen.findByLabelText('Verification fund')
    expect(within(box).getByText('Verification fund · 2026-Q4 · provisional rule')).toBeTruthy()
    expect(within(box).getByText('25%')).toBeTruthy()
    expect(box.textContent).toContain('so far, if the quarter closed now')
    expect(box.textContent).toContain("verifying another organization's risk (50% of the quarter's fund) · yours: 1 confirmed")
    expect(box.textContent).toContain('yours: 0 confirmed, 1 waiting for the operator, 0 refused')
    expect(box.textContent).toContain('none confirmed: its part is unspent')
    expect(within(box).getByText(FUND_RULE.text)).toBeTruthy()
    expect(box.textContent).not.toMatch(/USDC|250,?000|\$/) // a share of the quarter's fund, never an amount
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('records the kind its approver chooses when a report is published, and asks which obligation for a required one', async () => {
    const srv = serve()
    await start()
    fireEvent.click(tab(/^Share/))
    const s1 = card('share-s1')
    fireEvent.click(within(s1).getByText('Abnormal outflow at Across'))
    await within(s1).findByText('What will actually be shared · TLP:GREEN')
    expect(within(s1).getByText(FUND_RULE.text)).toBeTruthy()
    const kind = within(s1).getByLabelText('Recorded as') as HTMLSelectElement
    expect(kind.value).toBe('own-analysis')
    fireEvent.change(kind, { target: { value: 'required' } })
    const approve = within(s1).getByRole('button', { name: /Approve & share/ })
    expect(approve).toHaveProperty('disabled', true) // which obligation or agreement requires it, first
    const rule = "the supervisor's incident-reporting order"
    fireEvent.change(within(s1).getByLabelText('Which obligation or agreement'), { target: { value: rule } })
    expect(approve).toHaveProperty('disabled', false)
    fireEvent.click(approve)
    await waitFor(() => expect(posted(srv)).toEqual(['POST /api/orgs/kairos-pay/shares/s1/publish']))
    expect(srv.changes()[0].body).toEqual({ digest: 'dg-s1', contribution: { type: 'required', basis: rule } })
    expect(srv.unknown).toEqual([])
  })
})
