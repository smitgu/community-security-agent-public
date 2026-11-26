import { useState } from 'react'
import { ago, api } from '../api'
import { useStore } from '../store'
import type { ItemBrief, SourceInfo } from '../types'
import { detectedText, fmtCountdown, fmtSecs } from './Speed'
import { CloseButton } from './Collapse'
import { platformDown } from '../platformState'
import { inUse } from '../modelNames'
import { utc } from '../decided'

/** The schedule and the results of recent checks, in the words shown to members. */
function schedule(s: SourceInfo): string {
  if (s.push) return s.enabled ? 'push · on' : 'push · off'
  if (s.enabled === false) return 'off'
  if (s.refreshOff) return s.fetchedAt ? `refresh off · last fetched ${ago(Date.parse(s.fetchedAt) / 1000)}` : 'refresh off'
  const parts = [s.intervalSeconds ? `every ${fmtSecs(s.intervalSeconds)}` : '']
  if (s.conditional === true && s.checks) parts.push(`${s.notModified ?? 0} of ${s.checks} checks found no change`)
  else if (s.conditional === false) parts.push('checked less often (no change marker)')
  if (s.checkedAt) parts.push(`checked ${ago(Date.parse(s.checkedAt) / 1000)}`)
  if (s.nextCheck) parts.push(`next in ${fmtCountdown(Math.max(0, s.nextCheck - Date.now() / 1000))}`)
  return parts.filter(Boolean).join(' · ')
}

/** What the registry says of a source besides its schedule: its format, terms of use, whom it concerns and its TLP. */
function terms(s: SourceInfo) {
  if (!s.format) return null
  return (
    <div className="muted" style={{ fontSize: 10.5 }}>
      {s.formatTitle ?? s.format}
      {s.concerns && s.concerns !== 'all'
        ? s.concerns.members
          ? ` · for ${s.concerns.members} member${s.concerns.members === 1 ? '' : 's'} only`
          : ' · for the members an administrator names'
        : ''}
      {s.tlp && s.tlp !== 'CLEAR' ? ` · TLP:${s.tlp}` : ''} · terms:{' '}
      {s.termsUrl ? (
        <a href={s.termsUrl} target="_blank" rel="noreferrer">
          {s.terms}
        </a>
      ) : (
        s.terms
      )}
    </div>
  )
}

export function SourcesDrawer({ onClose }: { onClose: () => void }) {
  const all = useStore((s) => s.sources)
  // a source that is off is listed after those that are checked, said to be off
  const sources = [...all.filter((s) => s.enabled !== false || s.push), ...all.filter((s) => s.enabled === false && !s.push)]
  const sys = useStore((s) => s.platformHealth)
  const platformName = useStore((s) => s.installation?.platform?.name ?? 'Platform')
  // a local trial has no platform: the foot speaks of this installation only
  const trial = useStore((s) => Boolean(s.installation?.trial) && !s.installation?.platform)
  const ids = sys?.configures === true
  const status = useStore((s) => s.status)
  const push = useStore((s) => s.pushToast)
  const [file, setFile] = useState<File | null>(null)
  const [publisher, setPublisher] = useState('')
  const [tlp, setTlp] = useState('GREEN')
  const [busy, setBusy] = useState(false)
  const upload = async () => {
    if (!file) return
    setBusy(true)
    try {
      const it = await api.uploadOne<ItemBrief>('/intel/reports', file, { publisher: publisher || 'uploaded report', tlp })
      push(`Ingested: ${it.title}`, 'good')
      onClose()
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="scrim" onClick={onClose}>
      <div className="glass strong modal" onClick={(e) => e.stopPropagation()}>
        <CloseButton onClose={onClose} label="Close the sources" />
        <div className="kicker">Provenance</div>
        <h2>Where everything comes from</h2>
        <p className="sub">
          <>
            Nothing on the globe is simulated. Each item keeps its publisher, source link, and when it was last fetched.{' '}
            {sources.some((s) => s.refreshOff) ? 'Scheduled refresh is off.' : 'Sources are checked on their own schedules. Hover over a schedule to see why.'}{' '}
            A source only some members can see reaches only them.
            New items are matched against your files without a model. The operator manages the list of sources.
          </>
        </p>
        <div className="scroll-x">
          <table className="metrics">
            <thead>
              <tr>
                <th>Source</th>
                <th>Items</th>
                <th>Checked</th>
                <th>Changed</th>
                <th>Last new item</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  Ethereum mainnet <span className="muted">· blocks{ids && status?.rpc ? ` · ${status.rpc.replace('https://', '')}` : ''}</span>
                  {status?.error && <div className="stale" title={status.error}>chain read failing: {status.error}</div>}
                </td>
                <td className="num">{status?.blocksSeen ?? 0} blocks</td>
                <td className="num">every block (~3 s)</td>
                <td className="num">{status?.error ? 'not reading' : status?.blocksSeen ? 'live' : 'awaiting first block'}</td>
                <td className="muted">—</td>
              </tr>
              <tr>
                <td>
                  Chainlink ETH/USD, BTC/USD <span className="muted">· read on-chain</span>
                </td>
                <td className="num">2 feeds</td>
                <td className="num">60s</td>
                <td className="num">{status?.error ? 'not reading' : status?.prices?.eth ? 'live' : 'awaiting prices'}</td>
                <td className="muted">—</td>
              </tr>
              {sources.map((s) => (
                <tr key={s.feed ?? s.name} className={s.enabled === false && !s.push ? 'muted' : undefined}>
                  <td>
                    <a href={s.url} target="_blank" rel="noreferrer">
                      {s.name}
                    </a>
                    {s.note && <div className="muted" style={{ fontSize: 10.5 }}>{s.note}</div>}
                    {terms(s)}
                    {s.unread && (
                      <div className="stale">
                        the files of {s.unread.organizations} organization{s.unread.organizations === 1 ? '' : 's'} could not
                        be read: their packages are not in this check until they can be (read again by itself)
                      </div>
                    )}
                  </td>
                  <td className="num">{s.count}</td>
                  <td title={s.why}>
                    <span className="src-sched">{schedule(s)}</span>
                  </td>
                  <td className="num" title={s.fetchedAt ? s.fetchedAt.replace('T', ' ').replace('Z', ' UTC') : undefined}>
                    {s.fetchedAt ? ago(Date.parse(s.fetchedAt) / 1000) : '—'}
                    {s.stale && (
                      <div className="stale" title={s.error}>
                        last check failed · showing the last good copy
                      </div>
                    )}
                  </td>
                  <td className="src-sched" title={s.detection?.item}>
                    {detectedText(s.detection) || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {trial ? (
          <div className="section">
            <div className="h">This installation</div>
            <div style={{ fontSize: 12, color: 'var(--text2)' }}>
              Local trial, no platform. Files and shared records stay in the data folder on this computer.
            </div>
          </div>
        ) : (
          <div className="section">
            <div className="h">{platformName}</div>
            <div style={{ fontSize: 12, color: 'var(--text2)' }}>
              {sys?.ok ? `Connected${ids ? ` · ${sys.url}` : ''} · your model ${inUse(sys.agent) || 'not said'}` : `${platformName} ${platformDown(sys)}${ids && sys?.error ? `: ${sys.error}` : ''}`}
              {ids ? ` · tokens: ${sys?.auth?.mode ?? 'unknown'}${sys?.auth?.note ? ` (${sys.auth.note})` : ''}` : ''}
              {ids ? " · each organization's files stay in its own namespace" : " · each organization's files are kept apart"}
            </div>
            {sys?.commons?.manifest ? (
              <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 4 }}>
                {ids ? <>
                  Shared records: {sys.commons.manifest.records} records published by {sys.commons.commons}, each shared only
                  with the members allowed to read it · searchable in RAG collection {sys.commons.collection} · relations in
                  provenance graph {sys.commons.graph} ({sys.commons.manifest.nodes} nodes, {sys.commons.manifest.edges} edges) ·
                  updated {utc(sys.commons.manifest.updated)}
                </> : <>
                  Shared records: {sys.commons.manifest.records} records Orrery published, each shared only with the members
                  allowed to read it, searchable by your agent · updated {utc(sys.commons.manifest.updated)}
                </>}
              </div>
            ) : (
              <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 4 }}>Shared records not yet published to {platformName}.</div>
            )}
          </div>
        )}
        <div className="section">
          <div className="h">Add a threat report (CTI, post-mortem, advisory)</div>
          <div className="row" style={{ flexWrap: 'wrap' }}>
            <input type="file" accept=".pdf,.md,.txt,.json,.html" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <input type="text" placeholder="Publisher" value={publisher} onChange={(e) => setPublisher(e.target.value)} style={{ width: 160 }} />
            <select value={tlp} onChange={(e) => setTlp(e.target.value)}>
              {['CLEAR', 'GREEN', 'AMBER', 'AMBER+STRICT', 'RED'].map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
            <button className="btn primary sm" disabled={!file || busy} onClick={upload}>
              {busy ? <span className="spin" /> : null} Ingest
            </button>
          </div>
          <div className="note">
            A document already in a standard format (CSAF, CycloneDX, OpenVEX, STIX 2.1, OSV, CACAO) is read as that format.
            Any other report is read by the model, which says which standard it fits and how; what no standard carries is kept
            as facts, and every indicator it names is kept with its type. Only addresses that literally appear in it become
            IoCs, and they are watched live.
          </div>
        </div>
      </div>
    </div>
  )
}
