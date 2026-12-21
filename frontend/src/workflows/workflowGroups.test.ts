import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupWorkflowRows } from './workflowGroups.ts'
import { workflowRows } from './workflowRows.ts'

const entry = (id: string, projects: string[] | null) => ({
  id,
  file_name: `${id}.yaml`,
  name: id,
  description: null,
  projects,
  usable: projects !== null,
  unusable_reason: projects === null ? 'Bad.' : null,
  trigger_label: null,
  trigger_state: null,
  warnings: [],
})

const draft = (file_id: string, text: string, is_new = true) => ({
  file_id,
  is_new,
  text,
  version: null,
  task_id: null,
  reason: 'A reason.',
  created_at: '2026-12-20T10:00:00Z',
})

const PROJECTS = ['alpha', 'beta']

const grouped = (
  entries: Parameters<typeof workflowRows>[0],
  drafts: Parameters<typeof workflowRows>[1],
  names: string[],
) =>
  groupWorkflowRows(workflowRows(entries, drafts), names).map((g) => [
    g.title,
    g.rows.map((r) => r.id),
  ])

test('a group for each Project in their order, then Shared, then Other', () => {
  const entries = [
    entry('broken', null),
    entry('both', ['beta', 'alpha']),
    entry('b', ['beta']),
    entry('a2', ['alpha']),
    entry('stranger', ['gone']),
    entry('a1', ['alpha']),
  ]
  assert.deepEqual(grouped(entries, [], PROJECTS), [
    ['alpha', ['a2', 'a1']],
    ['beta', ['b']],
    ['Shared', ['both']],
    ['Other', ['broken', 'stranger']],
  ])
})

test('empty groups are left out', () => {
  assert.deepEqual(grouped([entry('b', ['beta'])], [], PROJECTS), [['beta', ['b']]])
  assert.deepEqual(grouped([], [], PROJECTS), [])
})

test('a file that names one Project twice names only it', () => {
  assert.deepEqual(grouped([entry('a', ['alpha', 'alpha'])], [], PROJECTS), [['alpha', ['a']]])
})

test('a file that names several Projects is Shared even if some are unknown', () => {
  const entries = [entry('half', ['alpha', 'gone']), entry('none', ['gone', 'lost'])]
  assert.deepEqual(grouped(entries, [], PROJECTS), [['Shared', ['half', 'none']]])
})

test('a Draft for an existing file stays on that file’s row, whatever its text names', () => {
  const rows = workflowRows([entry('a', ['alpha'])], [draft('a', 'projects: [beta]', false)])
  const groups = groupWorkflowRows(rows, PROJECTS)
  assert.deepEqual(
    groups.map((g) => [g.title, g.rows.length]),
    [['alpha', 1]],
  )
  assert.notEqual(groups[0].rows[0].draft, null)
})

test('a Draft for a new file goes in the group its text gives', () => {
  const drafts = [
    draft('one', 'version: 2\nprojects: [beta]\nsteps: []\n'),
    draft('block', 'projects:\n  - alpha\n'),
    draft('two', 'projects: [alpha, beta]\n'),
    draft('alias', 'x: &p [alpha]\nprojects: *p\n'),
  ]
  assert.deepEqual(grouped([entry('b', ['beta'])], drafts, PROJECTS), [
    ['alpha', ['block', 'alias']],
    ['beta', ['b', 'one']],
    ['Shared', ['two']],
  ])
})

test('a Draft for a new file whose Projects can’t be told is in Other', () => {
  const texts = [
    'projects: [alpha', // not YAML
    'projects: *nothing',
    'projects: alpha',
    'projects: [alpha, 1]',
    'projects: []',
    'steps: []',
    'just text',
    '',
    'projects: [gone]',
  ]
  const drafts = texts.map((text, i) => draft(`d${i}`, text))
  assert.deepEqual(grouped([], drafts, PROJECTS), [['Other', drafts.map((d) => d.file_id)]])
})
