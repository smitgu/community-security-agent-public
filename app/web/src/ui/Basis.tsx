import type { Support } from '../types'

const SUPPORT: Record<string, { label: string; color: string; hint: string }> = {
  verified: { label: 'verified', color: '#5ef2d0', hint: 'A party attested it (reviewer or shared verification result).' },
  parsed: { label: 'parsed', color: '#7cc4ff', hint: 'Read mechanically from code or configuration.' },
  supported: { label: 'quoted · supported', color: '#a9b8ff', hint: 'A quoted passage names both sides of the fact.' },
  unsupported: { label: 'quoted · unsupported', color: '#ff9a52', hint: 'A quote exists, but it does not connect the two sides.' },
  inferred: { label: 'inferred', color: '#ff6b8e', hint: 'No quote supports it; the model inferred it.' },
  stated: { label: 'stated in files', color: '#7cc4ff', hint: 'An uploaded file states this figure.' },
  missing: { label: 'no basis', color: '#ff4d7a', hint: 'Nothing in the evidence supports this. It is unknown, not zero.' },
}

export function Basis({ s, title }: { s: Support | 'stated' | 'missing' | string; title?: string }) {
  const m = SUPPORT[s] ?? { label: s, color: '#8fa3c8', hint: '' }
  return (
    <span className="tag state" style={{ ['--sc' as any]: m.color }} title={title ?? m.hint}>
      {m.label}
    </span>
  )
}
