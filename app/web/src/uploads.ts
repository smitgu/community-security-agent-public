/** How the screen sends an organization's files: in requests the server takes whole (``store.MAX_UPLOAD`` bytes and
 *  ``store.MAX_FILES`` files at most; tests/test_screens.py checks these against the server). A file over the limit
 *  for one file is not sent, and is said with why; the server says the same of what it does not keep. */
export const MAX_FILE = 32 * 1024 * 1024
export const MAX_FILES = 400
export const MAX_UPLOAD = 64 * 1024 * 1024
const PER_REQUEST = 40
// what one request carries, leaving room under MAX_UPLOAD for the form's own parts
const REQUEST_BYTES = 48 * 1024 * 1024

export type Picked = { file: File; path: string }
/** A file, or a folder of ``count`` files, not picked, sent or added, with why. */
export type Skipped = { path: string; why: string; count?: number }

/** Folders whose files are never sent: dependencies, build output and version control, which the server does not keep
 *  either (``store.safe_path``; tests/test_screens.py checks the two lists are the same). */
export const NOT_READ = ['node_modules', '.git', '__pycache__', '.venv', 'dist', 'build']
export const NOT_READ_WHY = 'in a dependency, build or version-control folder (not sent)'

/** The files of a chosen folder without those in a dependency, build or version-control folder, which are said as left
 *  out, one entry per such folder with how many files it held: they never take the places of the person's own files. */
export function withoutNotRead(list: Picked[]): { files: Picked[]; skipped: Skipped[] } {
  const files: Picked[] = []
  const folders = new Map<string, number>()
  for (const f of list) {
    const parts = f.path.split('/')
    const at = parts.findIndex((p, i) => i < parts.length - 1 && NOT_READ.includes(p))
    if (at < 0) files.push(f)
    else {
      const folder = `${parts.slice(0, at + 1).join('/')}/`
      folders.set(folder, (folders.get(folder) ?? 0) + 1)
    }
  }
  return { files, skipped: [...folders].map(([path, count]) => ({ path, why: NOT_READ_WHY, count })) }
}

const isZip = (p: Picked) => p.path.toLowerCase().endsWith('.zip')

/** The files in requests of at most 40 files and 48 MiB each, and the ones not sent, with why. */
export function uploadBatches(files: Picked[]): { batches: Picked[][]; skipped: Skipped[] } {
  const batches: Picked[][] = []
  const skipped: Skipped[] = []
  let cur: Picked[] = []
  let bytes = 0
  for (const f of files) {
    if (!isZip(f) && f.file.size > MAX_FILE) {
      skipped.push({ path: f.path, why: `over the ${MAX_FILE.toLocaleString('en-US')}-byte limit for one file: not sent` })
      continue
    }
    if (f.file.size > REQUEST_BYTES) {
      skipped.push({ path: f.path, why: 'a zip over 48 MiB: not sent; upload its folder, or the zip in smaller parts' })
      continue
    }
    if (cur.length && (cur.length >= PER_REQUEST || bytes + f.file.size > REQUEST_BYTES)) {
      batches.push(cur)
      cur = []
      bytes = 0
    }
    cur.push(f)
    bytes += f.file.size
  }
  if (cur.length) batches.push(cur)
  return { batches, skipped }
}

/** The files picked so far with the ones added now, as many as one upload takes (``MAX_FILES``, the server's limit:
 *  a workspace holds as many), and the ones left out, each with why: the screen never drops a file without saying so. */
export function pickUpTo(current: Picked[], added: Picked[]): { files: Picked[]; leftOut: Skipped[] } {
  const room = Math.max(0, MAX_FILES - current.length)
  return {
    files: [...current, ...added.slice(0, room)],
    leftOut: added.slice(room).map((f) => ({
      path: f.path,
      why: `past the ${MAX_FILES} files one upload takes, and a workspace holds (not picked)`,
    })),
  }
}

const files = (n: number) => `${n} ${n === 1 ? 'file' : 'files'}`
/** How many files ``list`` stands for (a folder entry counts its files). */
export const counted = (list: Skipped[]) => list.reduce((n, s) => n + (s.count ?? 1), 0)

/** ``list`` grouped by why, in the order each why first comes. */
export function byWhy(list: Skipped[]): [string, Skipped[]][] {
  const groups = new Map<string, Skipped[]>()
  for (const s of list) groups.set(s.why, [...(groups.get(s.why) ?? []), s])
  return [...groups]
}

/** What was left out before anything was sent, in words: how many, and each reason with what it left out (a folder
 *  with how many files it held; past five of one reason, how many more), so that no reason hides another. */
export function leftOutText(leftOut: Skipped[]): string {
  const n = counted(leftOut)
  const groups = byWhy(leftOut).map(([why, list]) => {
    const names = list.slice(0, 5).map((s) => (s.count != null ? `${s.path} (${files(s.count)})` : s.path)).join(', ')
    return `${why[0].toUpperCase()}${why.slice(1)}: ${names}${list.length > 5 ? `, and ${list.length - 5} more` : ''}.`
  })
  return `${n} ${n === 1 ? 'file was' : 'files were'} left out. ${groups.join(' ')}`
}

/** What an upload stored, and that some were not added (each is listed with why under it). */
export function notAddedText(skipped: Skipped[], stored: number): string {
  const n = counted(skipped)
  return `${stored ? `${files(stored)} stored` : 'No file was stored'}; ${n} ${n === 1 ? 'was' : 'were'} not added, each below with why.`
}
