import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Element, Root } from 'hast'
import remarkParse from 'remark-parse'
import remarkRehype from 'remark-rehype'
import { unified } from 'unified'
import { rehypePlugins, remarkPlugins, remarkRehypeOptions } from './markdown.ts'
import {
  type MermaidApi,
  mermaidConfig,
  mermaidRenderId,
  mermaidScratchIds,
  mermaidSource,
  renderDiagram,
} from './mermaid.ts'

test('Mermaid is initialized strict, dark and not on load', () => {
  assert.equal(mermaidConfig.securityLevel, 'strict')
  assert.equal(mermaidConfig.startOnLoad, false)
  assert.equal(mermaidConfig.theme, 'dark')
})

test('a render id is a valid CSS id made from a React id', () => {
  assert.equal(mermaidRenderId('«r1»'), 'mermaid-r1')
  assert.equal(mermaidRenderId('_r_1a_'), 'mermaid-_r_1a_')
  assert.equal(mermaidRenderId(':r2:'), 'mermaid-r2')
  assert.match(mermaidRenderId('«a b.c#d»'), /^[A-Za-z][\w-]*$/)
})

test('distinct React ids give distinct render ids', () => {
  const ids = ['«r1»', '«r2»', '«r10»', '_r_1_', '_r_2_'].map(mermaidRenderId)
  assert.equal(new Set(ids).size, ids.length)
})

test('the elements Mermaid renders a diagram in are named after its id', () => {
  assert.deepEqual(mermaidScratchIds('mermaid-r1'), ['dmermaid-r1', 'imermaid-r1'])
})

/** The `<pre>` elements of `text`, as the Markdown component's pipeline leaves them. */
function blocks(text: string): Element[] {
  const processor = unified()
    .use(remarkParse)
    .use(remarkPlugins)
    .use(remarkRehype, { allowDangerousHtml: true, ...remarkRehypeOptions('a') })
    .use(rehypePlugins('a'))
  const tree = processor.runSync(processor.parse(text)) as Root
  const found: Element[] = []
  const walk = (node: Root | Element) => {
    for (const child of node.children) {
      if (child.type !== 'element') continue
      if (child.tagName === 'pre') found.push(child)
      walk(child)
    }
  }
  walk(tree)
  return found
}

test('a mermaid fence is a diagram, with its source as written', () => {
  const [pre] = blocks('```mermaid\ngraph TD\n  A["<b>x</b> & y"] --> B\n```')
  assert.equal(mermaidSource(pre), 'graph TD\n  A["<b>x</b> & y"] --> B\n')
})

test('other code blocks are not diagrams', () => {
  for (const text of ['```\ngraph TD\n```', '```js\nlet a = 1\n```', '```mermaidx\na\n```']) {
    const [pre] = blocks(text)
    assert.equal(mermaidSource(pre), null, text)
  }
})

test('raw HTML mermaid code holding markup is not a diagram', () => {
  const [pre] = blocks('<pre><code class="language-mermaid">graph TD\n<a href="http://x">A</a></code></pre>')
  assert.equal(mermaidSource(pre), null)
})

/** A stand-in for the Mermaid API that records its calls. */
function fakeMermaid({ valid = true, renderFails = false } = {}) {
  const calls: string[] = []
  const api: MermaidApi = {
    async parse(text, options) {
      calls.push(`parse ${text} ${options.suppressErrors}`)
      return valid ? { diagramType: 'flowchart' } : false
    },
    async render(id, text) {
      calls.push(`render ${id} ${text}`)
      if (renderFails) throw new Error('no getBBox')
      return { svg: `<svg id="${id}"></svg>` }
    },
  }
  return { api, calls }
}

test('a valid diagram renders to its SVG', async () => {
  const { api, calls } = fakeMermaid()
  const removed: string[] = []
  const svg = await renderDiagram(async () => api, 'mermaid-r1', 'graph TD', (id) => removed.push(id))
  assert.equal(svg, '<svg id="mermaid-r1"></svg>')
  assert.deepEqual(calls, ['parse graph TD true', 'render mermaid-r1 graph TD'])
  assert.deepEqual(removed, [])
})

test('a diagram that does not parse falls back, without rendering', async () => {
  const { api, calls } = fakeMermaid({ valid: false })
  const svg = await renderDiagram(async () => api, 'mermaid-r1', 'nonsense', () => {})
  assert.equal(svg, null)
  assert.deepEqual(calls, ['parse nonsense true'])
})

test('a diagram that fails to render falls back and leaves nothing behind', async () => {
  const { api } = fakeMermaid({ renderFails: true })
  const removed: string[] = []
  const svg = await renderDiagram(async () => api, 'mermaid-r1', 'graph TD', (id) => removed.push(id))
  assert.equal(svg, null)
  assert.deepEqual(removed, ['mermaid-r1'])
})

test('a diagram falls back when Mermaid cannot be loaded or parse throws', async () => {
  const failedLoad = await renderDiagram(
    () => Promise.reject(new Error('chunk failed')),
    'mermaid-r1',
    'graph TD',
    () => {},
  )
  assert.equal(failedLoad, null)
  const throwing: MermaidApi = {
    parse: () => Promise.reject(new Error('boom')),
    render: () => Promise.reject(new Error('unreachable')),
  }
  assert.equal(await renderDiagram(async () => throwing, 'mermaid-r1', 'x', () => {}), null)
})
