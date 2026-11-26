import type { ReactNode } from 'react'
import { type PanelKey, useStore } from '../store'

const NAME: Record<PanelKey, string> = { rail: 'the chain and layers rail', panel: 'the side panel', detail: 'the detail card' }

/** Folds a window over the globe away, or opens it again; the choice is kept for this viewer. */
export function CollapseButton({ k, className = '' }: { k: PanelKey; className?: string }) {
  const folded = useStore((s) => s.collapsed[k])
  const toggle = useStore((s) => s.toggleCollapsed)
  // the arrow points where the window goes: the rail to the left, the side panel to the right, the card up
  const icon = k === 'rail' ? (folded ? '›' : '‹') : k === 'panel' ? (folded ? '‹' : '›') : folded ? '▾' : '▴'
  return (
    <button
      type="button"
      className={`btn sm ghost fold ${className}`}
      onClick={(e) => {
        e.stopPropagation()
        toggle(k)
      }}
      aria-expanded={!folded}
      aria-label={`${folded ? 'Expand' : 'Collapse'} ${NAME[k]}`}
      title={`${folded ? 'Expand' : 'Collapse'} ${NAME[k]}`}
    >
      {icon}
    </button>
  )
}

/** Closes a dialog: on a phone it fills the screen, so there is no outside left to click. It stays in view while the
 *  dialog scrolls. */
export function CloseButton({ onClose, label, disabled }: { onClose: () => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" className="btn sm ghost sheet-close" onClick={onClose} disabled={disabled} aria-label={label} title={label}>
      ✕
    </button>
  )
}

/** A window folded to a strip at the screen's edge (in a compact window, a button at the bottom): its name and a
 *  count stay in view, and it opens on click. */
export function Folded({ k, side, label, badge }: { k: 'rail' | 'panel'; side: 'left' | 'right'; label: string; badge?: ReactNode }) {
  const unfold = useStore((s) => s.setCollapsed)
  return (
    <div className={`hud ${side} glass folded`}>
      <button type="button" className="folded-btn" onClick={() => unfold(k, false)} aria-expanded={false} aria-label={`Expand ${NAME[k]}`} title={`Expand ${NAME[k]}`}>
        <span className="chev">{side === 'left' ? '›' : '‹'}</span>
        <span className="vt">{label}</span>
        {badge}
      </button>
    </div>
  )
}
