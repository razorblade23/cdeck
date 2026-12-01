import assert from 'node:assert/strict'
import { test } from 'node:test'
import { projectColour, projectColourStyle } from './colour.ts'

const coloursFrom = (firstId: number, count: number) =>
  Array.from({ length: count }, (_, i) => projectColour(firstId + i))

test('gives a Project the same colour every time, whatever was asked before', () => {
  const first = projectColour(8)
  coloursFrom(1, 20)

  assert.equal(projectColour(8), first)
  assert.equal(first, 'var(--project-colour-2)')
})

test('gives any 6 Projects with consecutive ids all different colours', () => {
  for (let firstId = 1; firstId <= 100; firstId++) {
    assert.equal(new Set(coloursFrom(firstId, 6)).size, 6, `ids from ${firstId}`)
  }
})

test('uses only the 6 Project colours', () => {
  assert.deepEqual(
    [...new Set(coloursFrom(1, 100))],
    [1, 2, 3, 4, 5, 6].map((n) => `var(--project-colour-${n})`),
  )
})

test('repeats the colours beyond 6', () => {
  for (let id = 1; id <= 100; id++) {
    assert.equal(projectColour(id + 6), projectColour(id))
  }
})

test('hands the colour to the styles as --project-colour', () => {
  assert.deepEqual(projectColourStyle(3), { '--project-colour': 'var(--project-colour-3)' })
})
