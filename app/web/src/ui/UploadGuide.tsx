import { useState } from 'react'

type Row = { upload: string; extracts: string; graph: string; enables: string }

const ROWS: Row[] = [
  { upload: 'Runbooks, incident procedures', extracts: 'response controls: each step with where, as whom, the exact command, how to check; approvals; time to effect; undo',
    graph: 'control → controls → component · account → executes → control · control → runs on → system', enables: '“do exactly this now” in an incident, prepared on one click' },
  { upload: 'Contracts (*.sol)', extracts: 'privileged functions: owner, keeper, pause, withdraw, limits', graph: 'control (contract call) → controls → component',
    enables: 'the exact transaction to propose, and who must sign it' },
  { upload: 'Key and access policies (IAM, KMS, Safe setup)', extracts: 'accounts, roles, signers, where each key is kept (not the key)',
    graph: 'account → executes → control', enables: 'naming who can revoke or rotate, and how fast' },
  { upload: 'Deploy files (docker-compose, Kubernetes, Terraform)', extracts: 'services, hosts, exposed ports, networks', graph: 'control → runs on → system',
    enables: 'aiming a step at the right host' },
  { upload: 'Architecture, trust boundaries', extracts: 'components, what each holds and moves, who can reach it', graph: 'component → part of → organization',
    enables: 'knowing what an event touches' },
  { upload: 'Manifests, lockfiles, SBOM', extracts: 'packages and exact versions', graph: 'component → uses → package',
    enables: 'matching advisories and malware precisely, not by name' },
  { upload: 'Configuration (.env.example, no secrets)', extracts: 'endpoints, providers, addresses', graph: 'component → calls / bridges via → service',
    enables: 'seeing dependencies on off-chain services' },
  { upload: 'Vendor list, provider contracts', extracts: 'external services and who operates them', graph: 'component → depends on → service',
    enables: 'knowing whom to ask, and which verifier can answer' },
]

/** Which uploads let the agent derive what, into which relations, and what that makes possible. */
export function UploadGuide() {
  const [open, setOpen] = useState(false)
  return (
    <div className="upload-guide">
      <button className="btn sm ghost" onClick={() => setOpen((v) => !v)}>
        {open ? '▴' : '▾'} What to upload, and what it makes possible
      </button>
      {open && (
        <>
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>Upload</th>
                  <th>The agent extracts</th>
                  <th>Relation in your private graph</th>
                  <th>So it can</th>
                </tr>
              </thead>
              <tbody>
                {ROWS.map((r) => (
                  <tr key={r.upload}>
                    <td>{r.upload}</td>
                    <td>{r.extracts}</td>
                    <td className="mono">{r.graph}</td>
                    <td>{r.enables}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
            Never upload secrets. Tell the agent where a key is kept and who may use it. Your files stay in your
            organization's private workspace unless you choose to share them.
          </div>
        </>
      )}
    </div>
  )
}
