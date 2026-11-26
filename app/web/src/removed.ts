import { byText, utc } from './decided'
import { useStore } from './store'
import type { RemovedFile } from './types'

/** A file of the organization a member removed, and no one stored again since (``filesRemoved``): whatever cites it
 *  (a finding, a plan, a draft, an answer) says its source was removed, rather than opening nothing. */
export const removedFile = (path: string): RemovedFile | null =>
  useStore.getState().bundle?.filesRemoved?.find((f) => f.path === path) ?? null

/** Who removed it and when, in words. */
export const removedText = (f: RemovedFile) => `source removed by ${byText(f.by)}, ${utc(f.at)}`
