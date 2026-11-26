import fs from 'node:fs'
import { join } from 'node:path'
import ts from 'typescript'
import { describe, expect, it } from 'vitest'

// Check member-facing strings in source, including text in templates and JSX. Developer comments are outside this check.
const SRC = join(import.meta.dirname, '..', 'src')
const INTERNAL = /Keycloak|OIDC|\bBFF\b|[Cc]ompanion|identity provider/

/** The texts of ``file`` a page can show, each with its line. */
function shown(file: string): { line: number; text: string }[] {
  const source = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const found: { line: number; text: string }[] = []
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateHead(node)
      || ts.isTemplateMiddle(node) || ts.isTemplateTail(node) || ts.isJsxText(node)) {
      found.push({ line: source.getLineAndCharacterOfPosition(node.getStart()).line + 1, text: node.text })
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return found
}

describe('What a member reads', () => {
  it('names no sign-in service or other internal part anywhere in the page', () => {
    const named = (fs.readdirSync(SRC, { recursive: true }) as string[])
      .filter((name) => /\.tsx?$/.test(name))
      .flatMap((name) => shown(join(SRC, name))
        .filter(({ text }) => INTERNAL.test(text)).map(({ line, text }) => `${name}:${line}: ${text}`))
    expect(named).toEqual([])
  })
})
