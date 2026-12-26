// The renderer as the page draws it, so that what a `T-42` resolves to is proved through it. Vite
// loads the components, which node cannot read by itself.
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

// What the modules read of a browser as they load.
Object.assign(globalThis, {
  window: {
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    location: { pathname: '/', search: '', hash: '' },
    history: { state: null, replaceState() {}, pushState() {} },
    navigator: { userAgent: '' },
  },
})

const vite = await createServer({
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  appType: 'custom',
  logLevel: 'error',
  optimizeDeps: { noDiscovery: true, include: [] },
})
after(() => vite.close())

const { Markdown } = await vite.ssrLoadModule('/src/markdown/Markdown.tsx')

/** The text of Project 3, with these of its numbers, and of other Projects', already read. */
function render(text: string, read: [projectId: number, number: number, title: string][]) {
  const client = new QueryClient()
  for (const [projectId, number, title] of read) {
    client.setQueryData(['board', 'task-number', projectId, number], {
      id: 300 + number,
      number,
      project_id: projectId,
      title,
    })
  }
  // A Task whose id is 7, which no `T-7` may name.
  client.setQueryData(['board', 'task', 7], { id: 7, number: 90, project_id: 3, title: 'Decoy' })
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client }, createElement(Markdown, { text, projectId: 3 })),
  )
}

test("T-7 is the Task with number 7 of the text's Project", () => {
  const html = render('See T-7.', [
    [3, 7, 'Weigh the flour'],
    [4, 7, 'Another Project'],
  ])
  assert.match(html, /<button[^>]*title="Weigh the flour"[^>]*>T-7<\/button>/)
  assert.doesNotMatch(html, /Decoy|Another Project/)
})

test('T-7 stays plain text where that Project has no number 7', () => {
  const html = render('See T-7.', [[4, 7, 'Another Project']])
  assert.match(html, /See T-7\./)
  assert.doesNotMatch(html, /<button|Decoy|Another Project/)
})

test('text read before an approval keeps a diagram as its code', () => {
  const html = renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(Markdown, {
        text: '```mermaid\ngraph TD %% hidden words\n```',
        projectId: 3,
        concealNothing: true,
      }),
    ),
  )
  assert.match(html, /<pre><code[^>]*>.*hidden words/s)
})
