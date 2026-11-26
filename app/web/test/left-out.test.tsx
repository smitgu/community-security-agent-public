import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { useStore } from '../src/store'
import { DivePanel } from '../src/ui/DivePanel'
import { MAX_FILES } from '../src/uploads'
import { serve, SESSION } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
  useStore.setState({ auth: SESSION as any, samples: [], bundle: null, platformHealth: { ok: true } as any })
})

const files = (n: number, from = 0) => Array.from({ length: n }, (_, i) => new File(['x'], `f${from + i}.txt`))
const pick = (list: File[]) =>
  fireEvent.change(document.querySelector('input[type="file"]:not([webkitdirectory])') as HTMLInputElement,
    { target: { files: list } })
/** A file of a folder chosen with Choose folder: the browser gives its path in the folder. */
const inFolder = (path: string) => {
  const f = new File(['x'], path.split('/').pop() as string)
  Object.defineProperty(f, 'webkitRelativePath', { value: path })
  return f
}
const pickFolder = (paths: string[]) =>
  fireEvent.change(document.querySelector('input[type="file"][webkitdirectory]') as HTMLInputElement,
    { target: { files: paths.map(inFolder) } })
const picked = () => Array.from(document.querySelectorAll('.filelist .fl-path')).map((d) => d.textContent)

describe('Picking files for the workspace', () => {
  it('keeps as many files as one upload takes and says how many were left out, and which', () => {
    render(<DivePanel />)
    pick(files(MAX_FILES + 50))
    expect(screen.getByRole('button', { name: `Analyze ${MAX_FILES} files` })).toBeTruthy()
    const note = screen.getByText(/50 files were left out/)
    expect(note.textContent).toContain(`Past the ${MAX_FILES} files one upload takes, and a workspace holds (not picked): f${MAX_FILES}.txt, `)
    expect(note.textContent).toContain('and 45 more')
    // a later pick past the limit is said too, added to what was said
    pick(files(2, 1000))
    expect(screen.getByText(/52 files were left out/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText(/files were left out/)).toBeNull()
  })

  it('says nothing was left out when nothing was', () => {
    render(<DivePanel />)
    pick(files(3))
    expect(screen.getByRole('button', { name: 'Analyze 3 files' })).toBeTruthy()
    expect(screen.queryByText(/left out/)).toBeNull()
  })

  it('keeps a file picked while a dropped folder is still being read', async () => {
    render(<DivePanel />)
    // a dropped folder whose listing comes only when the test lets it (a large folder takes seconds to walk)
    let list!: () => void
    const listed = new Promise<void>((resolve) => (list = resolve))
    const entry = (name: string) => ({ isFile: true, isDirectory: false, name, file: (cb: (f: File) => void) => cb(new File(['x'], name)) })
    let reads = 0
    const folder = {
      isFile: false, isDirectory: true, name: 'repo',
      createReader: () => ({
        readEntries: (cb: (e: unknown[]) => void) => (reads++ === 0 ? listed.then(() => cb([entry('a.ts'), entry('b.ts')])) : cb([])),
      }),
    }
    const zone = screen.getByText('Drop a folder, files or a .zip here').parentElement as HTMLElement
    fireEvent.drop(zone, { dataTransfer: { items: [{ webkitGetAsEntry: () => folder }], files: [] } })
    pick([new File(['x'], 'report.pdf')]) // picked while the folder is read
    expect(screen.getByRole('button', { name: 'Analyze 1 file' })).toBeTruthy()
    await act(async () => list())
    await waitFor(() => expect(screen.getByRole('button', { name: 'Analyze 3 files' })).toBeTruthy())
    expect(screen.getByText('report.pdf')).toBeTruthy()
    expect(screen.getByText('repo/a.ts')).toBeTruthy()
    expect(screen.queryByText(/left out/)).toBeNull()
  })

  it('keeps a file picked while the others are being uploaded', async () => {
    serve()
    let stored!: (v: { added: string[] }) => void
    const upload = vi.spyOn(api, 'upload').mockImplementation(
      () => new Promise((resolve) => (stored = resolve as (v: { added: string[] }) => void)) as any)
    render(<DivePanel />)
    pick(files(2))
    fireEvent.click(screen.getByRole('button', { name: 'Add files' }))
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
    pick([new File(['x'], 'late.pdf')]) // picked while the two are sent
    await act(async () => stored({ added: ['f0.txt', 'f1.txt'] }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Analyze 1 file' })).toBeTruthy())
    expect(screen.getByText('late.pdf')).toBeTruthy()
    expect(screen.queryByText('f0.txt')).toBeNull()
    upload.mockRestore()
  })

  it('leaves a chosen folder’s dependency, build and version-control folders out before anything is sent, and says so', () => {
    render(<DivePanel />)
    const deps = Array.from({ length: 420 }, (_, i) => `repo/node_modules/pkg${String(i).padStart(3, '0')}/index.js`)
    pickFolder([...deps, 'repo/app/escrow-notes.md', 'repo/.git/HEAD', 'repo/dist/bundle.js', 'repo/build/out.txt',
      'repo/app/threat-model.md', 'repo/zz-docs/runbook.md'])
    // the person's own files are all picked: the dependency folder takes none of the 400 places
    expect(picked()).toEqual(['repo/app/escrow-notes.md', 'repo/app/threat-model.md', 'repo/zz-docs/runbook.md'])
    expect(screen.getByRole('button', { name: 'Analyze 3 files' })).toBeTruthy()
    const note = screen.getByText(/423 files were left out/).textContent ?? ''
    expect(note).toContain('In a dependency, build or version-control folder (not sent): repo/node_modules/ (420 files), repo/.git/ (1 file), repo/dist/ (1 file), repo/build/ (1 file)')
    expect(note).not.toMatch(/one upload takes/)
  })

  it('says what was stored, and lists every file that was not, with why; nothing is sent twice', async () => {
    serve()
    const refused = Array.from({ length: 8 }, (_, i) => ({ path: `repo/x${i}.bin`, why: 'over the 2,000,000-byte limit for one file: not read' }))
    const upload = vi.spyOn(api, 'upload').mockResolvedValue({ added: ['a.md', 'b.md', 'c.md'], skipped: refused } as any)
    render(<DivePanel />)
    pick(files(11))
    fireEvent.click(screen.getByRole('button', { name: 'Add files' }))
    const note = await screen.findByText(/3 files stored; 8 were not added/)
    for (const r of refused) expect(note.closest('.not-added')?.textContent).toContain(r.path)
    expect(screen.queryByText(/failed/)).toBeNull()
    expect(screen.queryByText(/\.\./)).toBeNull()
    // what was sent is no longer picked: Add files sends nothing again
    expect(picked()).toEqual([])
    expect((screen.getByRole('button', { name: 'Add files' }) as HTMLButtonElement).disabled).toBe(true)
    expect(upload).toHaveBeenCalledTimes(1)
    upload.mockRestore()
  })
})
