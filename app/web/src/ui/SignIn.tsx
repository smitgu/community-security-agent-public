import { useEffect, useState } from 'react'
import { READ_FOR, reloadPage } from '../reload'
import { useStore } from '../store'
import { endSignIn, OTHER_ACCOUNT_LOGIN, signInHref } from '../signOut'

/** Why the last sign-in did not complete, by the code the server puts in the address (access.py SIGNIN_REFUSED): the
 *  screen says its own sentence for a code it knows and nothing for any other, since anyone may write a link
 *  (hunt5-sweep-04: the identity provider's error_description, or a link's own words, were said as Orrery's). */
export const SIGN_IN_REFUSED: Record<string, string> = {
  other_browser: 'This sign-in was not started in this browser, or it expired. Sign in again here.',
  refused: 'The sign-in service did not sign you in. Try again.',
  expired: 'This sign-in expired. Try again.',
  not_confirmed: 'The sign-in service did not confirm that you signed in just now. Sign in again.',
  failed: 'Sign-in did not complete. Try again.',
  no_subject: 'The sign-in service did not say who you are to Orrery. Whoever runs Orrery can fix it.',
  own_service: "This account is one of Orrery's own services. Sign in as yourself.",
  not_a_member: 'You are not a member of the organization you chose. Ask its administrators to add you.',
}

/** The sentence for ``code`` (SIGN_IN_REFUSED), or '' for a code the screen does not know. */
export function signInRefused(code: string | null): string {
  return code && Object.prototype.hasOwnProperty.call(SIGN_IN_REFUSED, code) ? SIGN_IN_REFUSED[code] : ''
}

/** Show sign-in for the connected provider and explain any interrupted or ended session. */
export function SignIn({ ended, restarted, unanswered }: { ended?: string | null; restarted?: boolean; unanswered?: string }) {
  const platformName = useStore((s) => s.installation?.platform?.name)
  const [error, setError] = useState('')
  const [left, setLeft] = useState('')
  const signOut = async () => {
    try {
      const l = await endSignIn()
      if (!l.length) return reloadPage()
      setLeft(`Signed out of Orrery. ${l.join(' ')}`)
      window.setTimeout(reloadPage, READ_FOR)
    } catch (e: any) {
      setLeft(e.message)
    }
  }
  useEffect(() => {
    const q = new URLSearchParams(window.location.search)
    const e = q.get('signin_error')
    if (e !== null) {
      setError(signInRefused(e))
      window.history.replaceState(null, '', window.location.pathname)
    }
  }, [])
  return (
    <div className="stage signin-stage">
      <div className="signin glass strong fade-in">
        <div className="brand">
          <div className="brand-mark" />
          <div className="brand-text">
            <h1>ORRERY</h1>
            <small>Community Security Agent</small>
          </div>
        </div>
        <p className="signin-tagline">See risks in context.</p>
        <a className="btn primary" href={signInHref()}>
          {platformName ? `Sign in with ${platformName}` : 'Sign in'} <span aria-hidden="true">↗</span>
        </a>
        <a className="btn sm" href={OTHER_ACCOUNT_LOGIN}>Sign in with another account</a>
        {error && <div className="signin-err">{error}</div>}
        {unanswered && <div className="signin-err">Whether you are signed in could not be told: {unanswered}</div>}
        {ended && restarted && <div className="signin-err">Your sign-in ended: {ended}.</div>}
        {ended && !restarted && (
          <div className="signin-err">
            Your sign-in no longer acts: {ended}{' '}
            <button className="btn sm" onClick={() => signOut()} title="Ends what is left of it here and in the other apps you signed in to">
              Sign out
            </button>
            {left && <div>{left}</div>}
          </div>
        )}
        <details className="entry-details signin-n">
          <summary>About sign-in</summary>
          <p>Sign in as yourself: your workspace opens, or you choose one if you have several. Scheduled work uses its own service identity.</p>
        </details>
      </div>
    </div>
  )
}
