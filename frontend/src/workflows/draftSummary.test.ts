import assert from 'node:assert/strict'
import { test } from 'node:test'
import { draftSummary, staleDraftQuestion } from './draftSummary.ts'

const read = (more: Record<string, unknown> = {}) => ({
  steps_added: [],
  steps_removed: [],
  steps_changed: [],
  projects_added: [],
  projects_removed: [],
  widens: [],
  stale: false,
  ...more,
})

test('a Draft that changes nothing says so', () => {
  const summary = draftSummary(read())
  assert.deepEqual(summary.lines, [])
  assert.equal(summary.empty, true)
  assert.deepEqual(summary.widens, [])
})

test('Steps added, removed and changed each get a line, in that order, naming the Steps', () => {
  const summary = draftSummary(
    read({ steps_changed: ['review'], steps_added: ['a', 'b'], steps_removed: ['old'] }),
  )
  assert.deepEqual(summary.lines, [
    { label: 'Steps added', items: ['a', 'b'] },
    { label: 'Steps removed', items: ['old'] },
    { label: 'Steps changed', items: ['review'] },
  ])
  assert.equal(summary.empty, false)
})

test('the change in Projects names those added and those removed', () => {
  const summary = draftSummary(read({ projects_added: ['web'], projects_removed: ['api', 'cli'] }))
  assert.deepEqual(summary.lines, [
    { label: 'Projects added', items: ['web'] },
    { label: 'Projects removed', items: ['api', 'cli'] },
  ])
})

test('what the Draft widens is kept apart, in the words the server gave', () => {
  const summary = draftSummary(read({ widens: ['Grants Bash(git push)', 'Adds the MCP server x'] }))
  assert.deepEqual(summary.lines, [])
  assert.deepEqual(summary.widens, ['Grants Bash(git push)', 'Adds the MCP server x'])
  assert.equal(summary.empty, false)
})

test('a fresh Draft is not stale, and a stale one says so', () => {
  assert.equal(draftSummary(read()).stale, false)
  assert.equal(draftSummary(read({ stale: true })).stale, true)
})

test('the question before a stale Draft opens names the file and what saving would replace', () => {
  const question = staleDraftQuestion('Review')
  assert.match(question, /"Review"/)
  assert.match(question, /older version/)
  assert.match(question, /replace the changes made to the file since/)
})

test('the question for a new file whose id is now taken says saving it as new will be refused', () => {
  assert.equal(
    staleDraftQuestion('triage', true),
    'A Workflow file named triage now exists, so saving this Draft as a new file will be refused. Open it anyway?',
  )
  assert.notEqual(staleDraftQuestion('triage'), staleDraftQuestion('triage', true))
})
