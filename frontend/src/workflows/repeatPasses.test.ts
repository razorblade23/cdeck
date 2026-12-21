import assert from 'node:assert/strict'
import { test } from 'node:test'
import { passGroups, waitingPass } from './repeatPasses.ts'

const outlined = (key: string, type: string, branches: { name: string; steps: unknown[] }[] = []) => ({
  key,
  type,
  detail: null,
  branches,
})
const outline = [
  outlined('implement', 'agent'),
  outlined('polish', 'repeat', [
    { name: 'steps', steps: [outlined('review', 'agent'), outlined('fix', 'agent')] },
  ]),
  outlined('wrap_up', 'agent'),
] as Parameters<typeof passGroups>[2]

const step = (key: string, state: string, pass_number: number | null = null, more = {}) => ({
  key,
  type: 'agent',
  state,
  pass_number,
  ...more,
})
const repeat = (state: string) => ({ ...step('polish', state), type: 'repeat', max_passes: 2 })

test('each Pass is a group headed "Pass n of max", the latest open and the earlier ones closed', () => {
  const steps = [
    step('implement', 'succeeded'),
    repeat('running'),
    step('review', 'succeeded', 1),
    step('fix', 'succeeded', 1),
    step('review', 'running', 2),
  ]

  const groups = passGroups(steps, 1, outline)

  assert.deepEqual(
    groups.map((g) => [g.heading, g.open]),
    [
      ['Pass 1 of 2', false],
      ['Pass 2 of 2', true],
    ],
  )
  assert.deepEqual(groups[0].entries, [
    { kind: 'step', index: 2 },
    { kind: 'step', index: 3 },
  ])
})

test('what the latest Pass has not reached is to come while the Repeat runs', () => {
  const steps = [repeat('running'), step('review', 'running', 1)]

  const [pass] = passGroups(steps, 0, outline)

  assert.deepEqual(pass.entries, [
    { kind: 'step', index: 1 },
    { kind: 'to-come', key: 'fix', type: 'agent', label: 'to come' },
  ])
})

test('a Step an early until match Skipped shows with its reason, in the Pass it was skipped in', () => {
  const steps = [
    repeat('succeeded'),
    step('review', 'succeeded', 1),
    step('fix', 'skipped', 1, { skip_reason: 'review.verdict matched, so the Repeat ended in Pass 1.' }),
  ]

  const [pass] = passGroups(steps, 0, outline)

  assert.deepEqual(pass.entries, [
    { kind: 'step', index: 1 },
    { kind: 'step', index: 2 },
  ])
})

test('a Step a Condition passed by is left out, and a Run that ended names the rest not reached', () => {
  const steps = [repeat('failed'), step('review', 'failed', 1), step('x', 'skipped', 1)]

  const [pass] = passGroups(steps, 0, outline)

  assert.deepEqual(pass.entries, [
    { kind: 'step', index: 1 },
    { kind: 'to-come', key: 'fix', type: 'agent', label: 'not reached' },
  ])
})

test('a Repeat that has recorded no Step has no Pass yet', () => {
  assert.deepEqual(passGroups([repeat('running')], 0, outline), [])
})

test('with no max known the heading is only the Pass number', () => {
  const steps = [{ ...repeat('running'), max_passes: null }, step('review', 'running', 1)]

  assert.equal(passGroups(steps, 0, outline)[0].heading, 'Pass 1')
})

test('the Gate or Asking Step a Run waits at names its Pass, and none outside a Repeat', () => {
  const steps = [
    step('implement', 'succeeded'),
    repeat('running'),
    step('ask', 'succeeded', 1),
    step('ask', 'waiting', 2),
  ]

  assert.equal(waitingPass(steps, 'ask'), 'Pass 2 of 2')
  assert.equal(waitingPass(steps, 'implement'), null)
  assert.equal(waitingPass(steps, 'nothing'), null)
})
