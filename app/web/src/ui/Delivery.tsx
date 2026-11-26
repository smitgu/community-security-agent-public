import { byText, utc as when } from '../decided'
import type { Delivery } from '../types'

/** What a published record's delivery says to its publisher: why its recipients may not all have been told, the
 *  attempts that failed, when it is tried again by itself (none after the last), who tells them now, and who told them
 *  after an attempt had failed; with the one button that tells them now (its record as it was published, nothing
 *  published again). The same on a share draft and on a result posted directly. Whom it told is never shown. */
export function DeliveryNote({ d, busy, disabled, onDeliver }: {
  d?: Delivery | null
  busy: boolean
  disabled?: boolean
  onDeliver: () => void
}) {
  if (!d) return null
  if (d.undelivered)
    return (
      <div className="mp-err delivery-note" role="status">
        {d.undelivered}.{' '}
        {d.delivering
          ? `Its recipients are being told now (${byText(d.delivering.by)}).`
          : d.retry
            ? `${d.retry.after === 'restart' ? 'Told again after the restart' : 'Told again by itself'} at ${when(d.retry.at)} (attempt ${d.retry.attempt} of ${d.retry.of}).`
            : `${d.attempts ?? 0} attempt(s) failed: it is not tried again by itself.`}{' '}
        <button className="btn sm" disabled={busy || disabled || !!d.delivering} onClick={onDeliver}>
          {busy || d.delivering ? <span className="spin" /> : null} Tell its recipients now
        </button>
      </div>
    )
  if (d.delivered_by)
    return (
      <div className="muted delivery-note">
        Its recipients were told by {byText(d.delivered_by.by)}, {when(d.delivered_by.at)}, after an attempt had failed
        {d.reached != null ? ` · reached ${d.reached} organization(s)` : ''}.
      </div>
    )
  return null
}
