// That the Card and the Child Tasks heading, as drawn, say what childTasks.ts works out. Vite loads
// the components, which node cannot read by itself.
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ComponentType } from 'react'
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

const { StateMarkers } = await vite.ssrLoadModule('/src/tasks/StateMarkers.tsx')
const { ChildTasksSection } = await vite.ssrLoadModule('/src/tasks/ChildTasksSection.tsx')

function parent(has_unfinished_run: boolean) {
  const child = (id: number, latest_run_state: string) => ({
    id,
    number: id,
    title: `Part ${id}`,
    column: 'later',
    latest_run_state,
  })
  return {
    id: 1,
    number: 1,
    project_id: 1,
    column: 'later',
    child_progress: { done: 0, total: 3 },
    children: [child(2, 'completed'), child(3, 'completed'), child(4, 'running')],
    has_unfinished_run,
    inside: null,
    blocked: false,
    blocked_by: [],
    blocked_child_ids: [],
    freed_by_wontfix: [],
    freed_by_wontfix_numbers: [],
  }
}

function draw(component: ComponentType<never>, props: object) {
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(component as ComponentType<object>, props),
    ),
  )
}

/** The words of the markup, without its tags. */
const words = (markup: string) => markup.replace(/<[^>]*>/g, '').replace(/\u00a0/g, ' ')

const card = (has_unfinished_run: boolean) =>
  draw(StateMarkers, { task: parent(has_unfinished_run) })

/** The section down to its first row. */
const heading = (has_unfinished_run: boolean) =>
  draw(ChildTasksSection, { task: parent(has_unfinished_run), onOpen() {} }).split('Part 2')[0]

test('the Card and the Child Tasks heading count the open Child Tasks whose Run Completed', () => {
  for (const markup of [card(false), heading(false)]) {
    assert.match(words(markup), /0\/3 done · 2 completed/)
    assert.match(markup, /class="state-bar"/)
  }
})

test('while the Parent Task has an unfinished Run, both count by Run state in place of done', () => {
  for (const markup of [card(true), heading(true)]) {
    assert.match(words(markup), /1 Running · 2 Completed/)
    assert.doesNotMatch(words(markup), /done/)
    assert.doesNotMatch(markup, /state-bar/)
  }
})
