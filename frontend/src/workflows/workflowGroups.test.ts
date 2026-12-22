import assert from 'node:assert/strict'
import { test } from 'node:test'
import { attentionSummary, groupWorkflowRows, isGroupOpen } from './workflowGroups.ts'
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

const open = (current: string | null, choices: [string, boolean][] = []) =>
  ['project:alpha', 'project:beta', 'shared', 'other'].filter((key) =>
    isGroupOpen(key, current, new Map(choices)),
  )

test('at first only the current Project’s group is open', () => {
  assert.deepEqual(open('alpha'), ['project:alpha'])
  assert.deepEqual(open('beta'), ['project:beta'])
})

test('the key a Project’s group gets is the one that opens it by default', () => {
  const entries = [
    entry('a', ['alpha']),
    entry('b', ['beta']),
    entry('both', ['alpha', 'beta']),
    entry('broken', null),
  ]
  const groups = groupWorkflowRows(workflowRows(entries, []), PROJECTS)
  assert.equal(groups.length, 4)
  assert.deepEqual(
    groups.filter((group) => isGroupOpen(group.key, 'alpha', new Map())).map((g) => g.title),
    ['alpha'],
  )
})

test('all are folded, Shared and Other too, with no group for the current Project', () => {
  assert.deepEqual(open('gamma'), [])
  assert.deepEqual(open(null), [])
  assert.deepEqual(open('Shared'), [])
  assert.deepEqual(open('Other'), [])
})

test('your choice wins over the default, also after the current Project changes', () => {
  const choices: [string, boolean][] = [
    ['project:alpha', false],
    ['shared', true],
  ]
  assert.deepEqual(open('alpha', choices), ['shared'])
  assert.deepEqual(open('beta', choices), ['project:beta', 'shared'])
  assert.deepEqual(open('beta', [['project:alpha', true]]), ['project:alpha', 'project:beta'])
})

const summary = (
  entries: Parameters<typeof workflowRows>[0],
  drafts: Parameters<typeof workflowRows>[1] = [],
) => attentionSummary(workflowRows(entries, drafts))

const warned = (id: string) => ({ ...entry(id, ['alpha']), warnings: ['A warning.'] })

test('the summary counts the files of each kind that needs attention', () => {
  assert.equal(summary([entry('a', null), entry('b', null)]), '2 not usable')
  assert.equal(summary([entry('a', ['alpha'])], [draft('a', '', false)]), '1 Draft')
  assert.equal(summary([], [draft('a', ''), draft('b', '')]), '2 Drafts')
  assert.equal(summary([warned('a'), warned('b')]), '2 with warnings')
})

test('the summary joins several kinds, and a file can count in more than one', () => {
  const broken = { ...entry('a', null), warnings: ['One.', 'Two.'] }
  assert.equal(
    summary([broken], [draft('a', '', false), draft('new', '')]),
    '1 not usable · 2 Drafts · 1 with warnings',
  )
})

test('there is no summary when nothing needs attention', () => {
  assert.equal(summary([entry('a', ['alpha'])]), '')
  assert.equal(summary([]), '')
})
