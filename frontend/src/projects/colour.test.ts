import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  CARD_BACKGROUND,
  PRESETS,
  STATE_COLOURS,
  contrast,
  isLegible,
  lighterShade,
  projectColour,
  projectColourStyle,
  stateLike,
} from './colour.ts'

const automatic = (id: number) => projectColour({ id, colour: null })

const coloursFrom = (firstId: number, count: number) =>
  Array.from({ length: count }, (_, i) => automatic(firstId + i))

test('gives a Project the same colour every time, whatever was asked before', () => {
  const first = automatic(8)
  coloursFrom(1, 20)

  assert.equal(automatic(8), first)
  assert.equal(first, PRESETS[1].value)
})

test('gives any 6 Projects with consecutive ids all different colours', () => {
  for (let firstId = 1; firstId <= 100; firstId++) {
    assert.equal(new Set(coloursFrom(firstId, 6)).size, 6, `ids from ${firstId}`)
  }
})

test('uses only the 6 presets when no colour was chosen', () => {
  assert.deepEqual(
    [...new Set(coloursFrom(1, 100))],
    PRESETS.map((p) => p.value),
  )
})

test('repeats the colours beyond 6', () => {
  for (let id = 1; id <= 100; id++) {
    assert.equal(automatic(id + 6), automatic(id))
  }
})

test('a chosen colour wins over the automatic one', () => {
  assert.equal(projectColour({ id: 1, colour: '#123456' }), '#123456')
})

test('hands the colour to the styles as --project-colour', () => {
  assert.deepEqual(projectColourStyle({ id: 3, colour: null }), {
    '--project-colour': PRESETS[2].value,
  })
  assert.deepEqual(projectColourStyle({ id: 3, colour: '#123456' }), {
    '--project-colour': '#123456',
  })
})

test('measures contrast as WCAG does', () => {
  assert.equal(contrast('#000000', '#ffffff'), 21)
  assert.equal(contrast('#ffffff', '#000000'), 21)
  assert.equal(contrast('#777777', '#777777'), 1)
  assert.ok(Math.abs(contrast('#777777', '#ffffff') - 4.48) < 0.01)
})

test('every preset is legible on a Card and none is like a state colour', () => {
  for (const { name, value } of PRESETS) {
    assert.ok(isLegible(value), `${name} is legible`)
    assert.equal(stateLike(value), null, `${name} is like no state`)
  }
})

test('a lighter shade is legible, and a legible colour is left as it is', () => {
  assert.equal(isLegible('#1e3a8a'), false)
  assert.ok(isLegible(lighterShade('#1e3a8a')))
  for (const { value } of PRESETS) assert.equal(lighterShade(value), value)
})

test('knows the state colour a colour is close to', () => {
  assert.equal(stateLike('#f59e0b')?.hue, 'amber')
  assert.equal(stateLike('#3b82f6')?.hue, 'blue')
  assert.equal(stateLike('#22c55e')?.hue, 'green')
  assert.equal(stateLike('#f472b6')?.hue, 'red')
})

test('the colours it assumes are the ones in index.css', () => {
  const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8')
  const variable = (name: string) => css.match(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1]

  assert.equal(variable('--raised-bg'), CARD_BACKGROUND)
  for (const [name, { value }] of Object.entries(STATE_COLOURS)) {
    assert.equal(variable(name), value, name)
  }
})

test('white text reads on both ends of the primary button gradient at 4.5:1', () => {
  const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8')
  const text = css.match(/--primary-text:\s*(#[0-9a-fA-F]{6})/)?.[1]
  const ends = css.match(/--primary-bg:\s*linear-gradient\([^)]*\)/)?.[0].match(/#[0-9a-fA-F]{6}/g)

  assert.ok(text)
  assert.equal(ends?.length, 2)
  for (const end of ends ?? []) {
    assert.ok(contrast(text, end) >= 4.5, `${end} is ${contrast(text, end).toFixed(2)}:1`)
  }
})
