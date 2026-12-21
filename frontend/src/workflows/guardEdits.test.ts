import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  addGuard,
  chooseGuardValue,
  guardWhenPath,
  fileVersion,
  guardCount,
  version1Warning,
  guardFields,
  guardLine,
  guardOffered,
  readGuard,
  removeGuard,
  setGuardField,
  setVersion,
} from './guardEdits.ts'
import { stepCard } from './stepCard.ts'
import { readStepTree, stepById } from './stepTree.ts'
import { type Edit, editYaml } from './yamlEdit.ts'

const FILE = `version: 2
projects: [a]
steps:
  - id: implement
    type: agent
    skill: implement
    output:
      type: object
      required: [outcome]
      properties:
        outcome: { type: string, enum: [done, blocked] }
        summary: { type: string }
    guard:
      when: { outcome: [done] }
      otherwise: "Stopped: {{ implement.outcome }}"
  - id: ok
    type: gate
    message: Go?
    answers: [go, {answer: stop, does: ends}]
  - id: pick
    type: condition
    value: implement.outcome
    cases: { done: [] }
`

const step = (text: string, id: string) => stepById(readStepTree(text).tree!, id)!

const edited = (text: string, edit: Edit): string => {
  const result = editYaml(text, edit)
  assert.equal(result.reason, null)
  return result.text!
}

test('a Guard is read from its Step and said as a line', () => {
  const guard = readGuard(step(FILE, 'implement'))
  assert.deepEqual(guard, {
    field: 'outcome',
    values: ['done'],
    otherwise: 'Stopped: {{ implement.outcome }}',
  })
  assert.equal(
    guardLine(guard!),
    'Carries on when `outcome` is `done`; otherwise: Stopped: {{ implement.outcome }}',
  )
  assert.equal(readGuard(step(FILE, 'ok')), null)
  assert.equal(stepCard(step(FILE, 'implement')).guard, guardLine(guard!))
  assert.equal(stepCard(step(FILE, 'ok')).guard, null)
})

test('a Guard is not listed under More', () => {
  assert.deepEqual(
    stepCard(step(FILE, 'implement')).more.map((field) => field.label),
    ['output'],
  )
})

test('a Guard may name an enum field of the output, a Gate answer or a Condition value', () => {
  assert.deepEqual(guardFields(FILE, step(FILE, 'implement')), [
    { name: 'outcome', values: ['done', 'blocked'] },
  ])
  assert.deepEqual(guardFields(FILE, step(FILE, 'ok')), [
    { name: 'answer', values: ['go', 'stop'] },
  ])
  assert.deepEqual(guardFields(FILE, step(FILE, 'pick')), [
    { name: 'value', values: ['done', 'blocked'] },
  ])
})

test('a Step with no choice to test has nothing to name', () => {
  const text = 'version: 2\nsteps:\n  - { id: n, type: notify, message: Hi }\n  - { id: m, type: model }\n'
  assert.deepEqual(guardFields(text, step(text, 'm')), [])
})

test('a Guard is added, changed and removed', () => {
  const gate = step(FILE, 'ok')
  const added = edited(FILE, addGuard(gate, guardFields(FILE, gate)[0]))
  assert.deepEqual(readGuard(step(added, 'ok')), {
    field: 'answer',
    values: ['go'],
    otherwise: 'The Run stopped at ok.',
  })
  const implement = step(added, 'implement')
  const other = edited(added, setGuardField(implement, { name: 'outcome', values: ['blocked'] }, 'Hm'))
  assert.deepEqual(readGuard(step(other, 'implement')), {
    field: 'outcome',
    values: ['blocked'],
    otherwise: 'Hm',
  })
  const removed = edited(added, removeGuard(step(added, 'implement')))
  assert.equal(readGuard(step(removed, 'implement')), null)
  assert.equal(guardCount(removed), 1)
})

test('the file version is read, changed, and gates the Guard', () => {
  assert.equal(fileVersion(FILE), '2')
  assert.equal(fileVersion('projects: [a]\nsteps: []\n'), '1')
  assert.equal(fileVersion('version: 3\nsteps: []\n'), null)
  assert.equal(guardOffered(FILE), true)
  assert.equal(guardOffered('version: 1\nsteps: []\n'), false)
  assert.equal(edited('version: 1\nname: N\nsteps: []\n', setVersion('2')), 'version: 2\nname: N\nsteps: []\n')
  assert.equal(guardCount(FILE), 1)
})

test('a Guard on a Repeat step tests `met` and is written with booleans', () => {
  const text = `version: 2
projects: [a]
steps:
  - id: polish
    type: repeat
    max: 2
    until: { value: review.verdict, in: [clean] }
    steps:
      - id: review
        type: model
        output:
          type: object
          required: [verdict]
          properties:
            verdict: { type: string, enum: [clean, fix] }
`
  const step = stepById(readStepTree(text).tree!, 'polish')!
  const [field] = guardFields(text, step)
  assert.deepEqual(field, { name: 'met', values: ['true', 'false'], boolean: true })
  const added = editYaml(text, addGuard(step, field)).text!
  const guard = readGuard(stepById(readStepTree(added).tree!, 'polish')!)!
  assert.deepEqual(guard, { field: 'met', values: ['true'], otherwise: 'The Run stopped at polish.' })
  assert.match(added, /met:\s*\[true\]|met:\n\s*- true/)
  const [insert] = chooseGuardValue(guardWhenPath(step, 'met'), ['true'], 'false', true, field)
  assert.deepEqual(insert, { op: 'insert', path: [...step.path, 'guard', 'when', 'met'], value: false })
})

test('a version 1 warning counts Guards and Repeat steps', () => {
  const both = `version: 1
projects: [a]
steps:
  - id: polish
    type: repeat
    max: 2
    until: { value: review.verdict, in: [clean] }
    steps:
      - id: review
        type: model
        guard: { when: { verdict: [clean] }, otherwise: Stop }
`
  assert.equal(version1Warning('version: 1\nsteps: []\n'), null)
  assert.equal(
    version1Warning(both),
    'A Step has a Guard and A Step is a Repeat, which version 1 refuses. Set version 2 or remove them.',
  )
  assert.equal(
    version1Warning(both.replace(/ {2}- id: polish[\s\S]*/, '  - {id: p, type: repeat}\n')),
    'A Step is a Repeat, which version 1 refuses. Set version 2 or remove it.',
  )
})
