import { useStore } from '../../store'
import { Problem, Reading } from './common'
import { useAdmin, when } from './read'

type Entry = { targets: string[]; since: string; until?: string; basis: string; approved_by: { name?: string }; approved_at: string }
export type AdminOrg = {
  id: string
  name: string
  created?: number
  kind: string | null
  roles: string[]
  demoRole: string | null
  provides: { id: string; name: string }[]
  trusted: Entry | null
  results: number
  files: number
  analysed: string | null
  // null: the mock has no background work, so its cell stays blank; ``quiet``: the ACP's own work, said by ``message``
  background: {
    service: string | null
    state: string
    quiet?: boolean
    reason?: string | null
    message?: string | null
    since?: string | null
    checked?: string | null
    unanswered?: string | null
  } | null
}

/** A sentence with one final stop, whether or not the backend's words already end with one. */
const sentence = (text: string) => (/[.!?]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`)

/** The organizations in the community, each with its roles and what it declares it operates, maintains or can verify,
 *  its entry on the trusted verifier list, and the status of its service identity. */
export function Organizations() {
  const installation = useStore((s) => s.installation)
  const platform = installation?.platform?.name
  const { data, error } = useAdmin<{ organizations: AdminOrg[]; operators: { group: string | null } }>('/admin/organizations')
  if (error) return <Problem text={`The organizations could not be read: ${error}`} />
  if (!data) return <Reading what="the organizations" />
  const names = new Map(data.organizations.flatMap((o) => o.provides.map((p) => [p.id, p.name] as const)))
  return (
    <>
      <p className="admin-note">
        {installation?.trial ? 'The local trial browser operates this deployment.' : (
          <>
            Who operates this deployment: {platform ? `${platform}'s platform administrators` : 'platform administrators'}
            {data.operators.group ? <>, and the members of the realm group <b className="mono">{data.operators.group}</b></> : ''},
            as each person's sign-in says (<span className="mono">ORRERY_OPERATOR_GROUP</span>
            {data.operators.group ? '' : ' names no group'}).
          </>
        )}
      </p>
      <div className="scroll-x">
        <table className="admin-table" aria-label="Organizations">
          <thead>
            <tr>
              <th>Organization</th>
              <th>Roles</th>
              <th>Operates, maintains or can verify</th>
              <th>Trusted verifier list</th>
              <th>Results</th>
              <th>Files · last analysis</th>
              <th>Work no person starts</th>
            </tr>
          </thead>
          <tbody>
            {data.organizations.map((o) => (
              <tr key={o.id}>
                <td>
                  <b>{o.name}</b> <span className="muted mono">{o.id}</span>
                  {o.kind && <div className="muted">{o.kind}</div>}
                  {o.demoRole && <div className="muted">demo role: {o.demoRole}</div>}
                </td>
                <td>{o.roles.length ? o.roles.map((r, i) => <span key={r} className="tag">{r}{i === 0 && o.roles.length > 1 ? ' (main)' : ''}</span>) : <span className="muted">no profile saved</span>}</td>
                <td>{o.provides.length ? o.provides.map((p) => p.name).join(', ') : <span className="muted">nothing declared</span>}</td>
                <td>
                  {o.trusted ? (
                    <>
                      <span className="tag verified">listed</span> {o.trusted.targets.map((t) => names.get(t) ?? t).join(', ')}
                      <div className="muted">
                        since {when(o.trusted.since)}
                        {o.trusted.until ? ` until ${when(o.trusted.until)}` : ''} · approved by {o.trusted.approved_by?.name ?? 'no one on record'}
                      </div>
                    </>
                  ) : (
                    <span className="muted">not listed: its results are not counted</span>
                  )}
                </td>
                <td className="mono">{o.results}</td>
                <td>
                  {o.files} file{o.files === 1 ? '' : 's'}
                  <div className="muted">{o.analysed ? when(o.analysed) : 'not analysed'}</div>
                </td>
                <td>
                  {(() => {
                    const b = o.background
                    if (!b) return null
                    if (b.quiet) return <div className="muted">{b.message ? sentence(b.message) : null}</div>
                    return (
                      <>
                        {b.service ? <span className="mono">{b.service}</span> : <span className="muted">no service identity</span>}
                        <div className={b.state === 'stopped' ? '' : 'muted'} title={b.message ?? undefined}>
                          {b.state === 'acting'
                            ? 'acts'
                            : b.state === 'stopped'
                              ? `stopped: ${b.reason}`
                              : b.unanswered
                                ? 'not known'
                                : 'not asked yet'}
                          {b.since ? `, since ${when(b.since)}` : ''}
                        </div>
                        {b.unanswered && (
                          <div>
                            no answer{b.checked ? ` when asked ${when(b.checked)}` : ''}: {b.unanswered}
                          </div>
                        )}
                      </>
                    )
                  })()}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="admin-note muted">
        {installation?.trial ? 'Choose a sample workspace on the first screen or in the account menu.' : (
          <>
            A platform administrator creates organizations and adds members using the platform's administration commands.
            Organization administrators can invite members in {platform ? `${platform}'s Organization panel` : 'the Organization panel'},
            which they can open from their Orrery account menu when acting for that organization.
          </>
        )}
        {' An organization appears here once its workspace is opened in Orrery. An anonymous disclosure stays anonymous.'}
      </p>
    </>
  )
}
