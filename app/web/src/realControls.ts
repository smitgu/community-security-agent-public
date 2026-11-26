import { isMockReply } from './ui/MockReply'
import type { Control } from './ui/Incidents'

// one typed list, so a selector that finds none answers the same value between reads (a new [] each time loops React)
const NO_CONTROLS: Control[] = []

/** The response controls an agent read from the organization's files. A scripted reply's controls are an example of
 *  the form, not what the files say: they are neither counted nor named outside a block tagged as mock. */
export function realControls(doc: { llm?: string | null; controls?: Control[] } | null | undefined): Control[] {
  return !doc || isMockReply(doc.llm) ? NO_CONTROLS : (doc.controls ?? NO_CONTROLS)
}
