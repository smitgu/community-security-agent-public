import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { count } from '../src/count'
import { stepWords } from '../src/steps'
import { Markdown } from '../src/ui/Markdown'

// What an answer and the counts around it read like: a list the model wrote with blank lines between its items is one
// list, numbered 1, 2, 3 (each item once came out as its own list, every one "1."); one file is "1 file".

describe('An answer’s list', () => {
  it('renders emphasis without treating underscores inside identifiers as emphasis', () => {
    const { container } = render(<Markdown text={'*Decision*: use _one source_, keep snake_case and a_b_c.'} />)
    expect([...container.querySelectorAll('em')].map((item) => item.textContent)).toEqual(['Decision', 'one source'])
    expect(container.textContent).toContain('snake_case and a_b_c')
  })

  it('renders nested emphasis and bold while keeping identifiers and multiplication intact', () => {
    const { container } = render(<Markdown text={'***Decision*** and _**Note**_. __init__, snake_case, a_b_c and 2 * 3 * 4.'} />)
    expect([...container.querySelectorAll('em b')].map((item) => item.textContent)).toEqual(['Decision', 'Note'])
    expect(container.textContent).toBe('Decision and Note. __init__, snake_case, a_b_c and 2 * 3 * 4.')
  })

  it.each(['2 ** 3 is 8', '*** heading'])('keeps adjacent asterisks as written without empty emphasis: %s', (text) => {
    const { container } = render(<Markdown text={text} />)
    expect(container.textContent).toBe(text)
    expect(container.querySelector('em')).toBeNull()
  })

  it('stays one list across the blank lines between its items', () => {
    const { container } = render(<Markdown text={'Verify first:\n\n1. Preprint servers\n\n2. The summary API\n\n3. The package index\n\nThe rest can wait.'} />)
    const lists = container.querySelectorAll('ol')
    expect(lists.length).toBe(1)
    expect([...lists[0].querySelectorAll('li')].map((li) => li.textContent)).toEqual(['Preprint servers', 'The summary API', 'The package index'])
    expect(lists[0].getAttribute('start')).toBeNull()
    expect(screen.getByText('The rest can wait.').tagName).toBe('P')
  })

  it('keeps the number a list starts at, and ends at a paragraph or a heading', () => {
    const { container } = render(<Markdown text={'1. One\n\nBetween.\n\n2. Two\n3. Three\n\n## Next\n\n- a\n\n- b'} />)
    const [first, second] = [...container.querySelectorAll('ol')]
    expect(first.querySelectorAll('li').length).toBe(1)
    expect(second.getAttribute('start')).toBe('2')
    expect(second.querySelectorAll('li').length).toBe(2)
    expect(container.querySelectorAll('ul li').length).toBe(2)
  })
})

describe('A step of the agent', () => {
  it('describes each action in words and skips tool loading', () => {
    expect(stepWords('read_file')).toBe('reading a file')
    expect(stepWords('shared_records')).toBe("reading verifiers' published results")
    expect(stepWords('a_tool_of_a_later_release')).toBe('looking something up')
    for (const none of ['select_tools', undefined, null, '']) expect(stepWords(none)).toBeNull()
  })
})

describe('A count says one or several', () => {
  it('in the words around an analysis', () => {
    expect(count(1, 'file')).toBe('1 file')
    expect(count(2, 'file')).toBe('2 files')
    expect(count(1, 'dependency', 'dependencies')).toBe('1 dependency')
    expect(count(0, 'lookup')).toBe('0 lookups')
  })
})
