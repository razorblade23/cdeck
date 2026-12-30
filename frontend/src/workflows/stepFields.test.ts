import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { parse } from 'yaml'
import { stepCard } from './stepCard.ts'
import { OPEN_FIELDS, shortValue } from './stepFields.ts'
import { branchesOf, readStepTree, type StepList, type TreeStep } from './stepTree.ts'

const all = (list: StepList): TreeStep[] =>
  list.steps.flatMap((step) => [step, ...branchesOf(step).flatMap(all)])

const cardOf = (step: string) => stepCard(readStepTree(`steps:\n  - ${step}\n`).tree!.steps[0])

const more = (step: string) => cardOf(step).more.map((f) => `${f.label}: ${f.value}`)

test('the fields that are not open go under More, in file order', () => {
  assert.deepEqual(
    more(
      '{ id: a, type: agent, skill: s, model: opus, grants: [node], limits: { minutes: 5 }, ask: { questions: q } }',
    ),
    ['model: opus', 'grants: ["node"]', 'limits: {"minutes":5}', 'ask: {"questions":"q"}'],
  )
})

test('a card with only open fields has nothing under More', () => {
  assert.deepEqual(more('{ id: n, type: notify, message: Hi }'), [])
})

test('a Model step shows its backend openly and its model under More', () => {
  const card = cardOf('{ id: m, type: model, backend: laptop, model: qwen3, fails_on: [x] }')
  assert.deepEqual(card.facts, [{ label: 'Backend', value: 'laptop' }])
  assert.deepEqual(
    card.more.map((f) => f.label),
    ['model', 'fails_on'],
  )
})

test('a Condition keeps its cases as branches, not under More', () => {
  assert.deepEqual(
    more('{ id: c, type: condition, value: a.x, cases: { y: [] }, otherwise: [] }'),
    [],
  )
})

test('a Repeat keeps its steps as its branch, not under More', () => {
  assert.deepEqual(
    more('{ id: r, type: repeat, max: 2, until: { value: a.x, in: [y] }, steps: [] }'),
    [],
  )
})

const shapes = (step: string) =>
  cardOf(step).more.map(({ label, items, pairs, nested }) => ({ label, items, pairs, nested }))

test('each value under More is sorted by its shape before it is cut short', () => {
  assert.deepEqual(
    shapes(
      '{ id: a, type: agent, skill: s, model: opus, grants: [python, node, 3], limits: { turns: 30, spend: 2 }, output: { type: object, properties: { x: { type: string } } }, fails_on: [] }',
    ),
    [
      { label: 'model', items: undefined, pairs: undefined, nested: undefined },
      { label: 'grants', items: ['python', 'node', '3'], pairs: undefined, nested: undefined },
      {
        label: 'limits',
        items: undefined,
        pairs: [
          { key: 'turns', value: '30' },
          { key: 'spend', value: '2' },
        ],
        nested: undefined,
      },
      { label: 'output', items: undefined, pairs: undefined, nested: true },
      { label: 'fails_on', items: [], pairs: undefined, nested: undefined },
    ],
  )
})

test('a list that holds a mapping is nested, and an item too long is cut short', () => {
  const [listed, long] = cardOf(
    `{ id: a, type: agent, skill: s, ask: [{ q: x }], grants: [${'g'.repeat(200)}] }`,
  ).more
  assert.equal(listed.nested, true)
  assert.equal(listed.items, undefined)
  assert.deepEqual(long.items, [`${'g'.repeat(120)}…`])
})

test('a long or many-lined value is cut short under More', () => {
  assert.equal(shortValue('one\ntwo'), 'one…')
  assert.equal(shortValue('x'.repeat(200)), `${'x'.repeat(120)}…`)
  assert.equal(shortValue('short'), 'short')
})

const references = readdirSync(new URL('../../../docs/workflows/', import.meta.url))
  .filter((name) => name.endsWith('.yaml'))
  .map((name) => new URL(`../../../docs/workflows/${name}`, import.meta.url))
references.push(new URL('./fixtures/pipeline.yaml', import.meta.url))

test('every field each shipped reference file sets is on its card or under More', () => {
  let seen = 0
  for (const url of references) {
    const text = readFileSync(url, 'utf8')
    const reading = readStepTree(text)
    assert.equal(reading.reason, null, url.pathname)
    const written = (list: unknown[]): Record<string, unknown>[] =>
      list.flatMap((item) => {
        const step = item as Record<string, unknown>
        const cases = Object.values((step.cases as object | undefined) ?? {})
        return [
          step,
          ...cases.flatMap((c) => written(c as unknown[])),
          ...written((step.otherwise as unknown[]) ?? []),
          ...(step.type === 'repeat' ? written((step.steps as unknown[]) ?? []) : []),
        ]
      })
    const steps = written((parse(text) as { steps: unknown[] }).steps)
    const trees = all(reading.tree!)
    assert.equal(trees.length, steps.length)
    steps.forEach((raw, index) => {
      const step = trees[index]
      const card = stepCard(step)
      const shown = new Set([
        ...OPEN_FIELDS[step.kind],
        ...card.more.map((f) => f.label),
        'id',
        'type',
        ...(step.kind === 'condition' ? ['cases', 'otherwise'] : []),
        ...(step.kind === 'repeat' ? ['steps'] : []),
      ])
      for (const key of Object.keys(raw)) {
        assert.ok(shown.has(key), `${url.pathname} step ${step.id}: ${key} is not on its card`)
        seen++
      }
      // What is not open is under More, and nothing is under More twice.
      const labels = card.more.map((f) => f.label)
      assert.equal(new Set(labels).size, labels.length)
      for (const key of labels) assert.ok(!OPEN_FIELDS[step.kind].includes(key))
    })
  }
  assert.ok(seen > 20)
})

test("a description step's pull_request goes under More", () => {
  assert.deepEqual(more('{ id: d, type: agent, changes_files: false, pull_request: { body: text } }'), [
    'pull_request: {"body":"text"}',
  ])
})

test('an Agent step shows its fallback under More', () => {
  assert.deepEqual(more('{ id: a, type: agent, fallback: { agent: codex, model: gpt-x } }'), [
    'fallback: {"agent":"codex","model":"gpt-x"}',
  ])
})

test('findings, which has no field of its own, is shown under More', () => {
  assert.deepEqual(more('{ id: a, type: agent, findings: list }'), ['findings: list'])
})
