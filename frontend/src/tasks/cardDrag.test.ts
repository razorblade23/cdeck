import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cardSortingStrategy, dropUnderPointer } from './cardDrag.ts'

const rect = (left: number, top: number, width: number, height: number) => ({
  left,
  top,
  width,
  height,
  right: left + width,
  bottom: top + height,
})

type Rect = ReturnType<typeof rect>

/** A Column from (0, 0) to (630, 400), with its Cards, and an empty Column below it. */
const board = (cards: Record<number, Rect>) => ({
  columns: [
    { id: 'column', cardIds: Object.keys(cards).map(Number) },
    { id: 'other', cardIds: [] },
  ],
  rects: new Map<string | number, Rect>([
    ['column', rect(0, 0, 630, 400)],
    ['other', rect(0, 420, 630, 100)],
    ...Object.entries(cards).map(([id, r]) => [Number(id), r] as const),
  ]),
})

/** Two Cards in one row, under the Column's header. */
const row = board({ 1: rect(10, 50, 300, 100), 2: rect(320, 50, 300, 100) })
/** Three Cards in two columns, the third wrapped onto a second row. */
const wrapped = board({
  1: rect(10, 50, 300, 100),
  2: rect(320, 50, 300, 100),
  3: rect(10, 160, 300, 100),
})
/** Two Cards stacked. */
const stack = board({ 1: rect(10, 50, 610, 100), 2: rect(10, 160, 610, 100) })

/** The Card from elsewhere that is dragged in. */
const ELSEWHERE = 9

/** The first collision of a drag of `active` at (x, y), if any. */
function collisionAt(
  { columns, rects }: ReturnType<typeof board>,
  active: number,
  x: number,
  y: number,
) {
  const args = {
    active: { id: active },
    pointerCoordinates: { x, y },
    droppableRects: rects,
    droppableContainers: [...rects.keys()].map((id) => ({ id })),
  } as unknown as Parameters<ReturnType<typeof dropUnderPointer>>[0]
  return dropUnderPointer(columns)(args)[0]
}

/** What a drop at (x, y) lands on, if anything. */
const dropAt = (...args: Parameters<typeof collisionAt>) => collisionAt(...args)?.id

for (const active of [1, ELSEWHERE]) {
  const from = active === ELSEWHERE ? 'from elsewhere' : 'of the same Column'

  test(`takes the place of the Card under the pointer, side by side, ${from}`, () => {
    assert.equal(dropAt(row, active, 100, 100), 1)
    assert.equal(dropAt(row, active, 500, 100), 2)
    assert.equal(dropAt(wrapped, active, 100, 200), 3)
  })

  test(`between Cards side by side takes the nearer one's place, ${from}`, () => {
    assert.equal(dropAt(row, active, 312, 100), 1)
    assert.equal(dropAt(row, active, 318, 100), 2)
  })

  test(`between wrapped rows takes the nearer Card's place, ${from}`, () => {
    assert.equal(dropAt(wrapped, active, 100, 152), 1)
    assert.equal(dropAt(wrapped, active, 100, 158), 3)
    assert.equal(dropAt(wrapped, active, 500, 156), 2)
  })

  test(`goes to the end below Cards side by side, ${from}`, () => {
    assert.equal(dropAt(row, active, 100, 300), 'column')
    assert.equal(dropAt(row, active, 500, 151), 'column')
    assert.equal(dropAt(wrapped, active, 100, 300), 'column')
  })

  test(`goes to the end after the last Card of a row, ${from}`, () => {
    assert.equal(dropAt(row, active, 625, 100), 'column')
    // The empty place beside the wrapped Card.
    assert.equal(dropAt(wrapped, active, 500, 200), 'column')
  })

  test(`takes the place of a Card beside the first one, ${from}`, () => {
    assert.equal(dropAt(row, active, 5, 100), 1)
    assert.equal(dropAt(wrapped, active, 5, 200), 3)
    // Beside a row that isn't the last, there is still a Card to come.
    assert.equal(dropAt(wrapped, active, 625, 100), 2)
  })

  test(`lands on nothing outside every Column, ${from}`, () => {
    assert.equal(dropAt(row, active, 700, 100), undefined)
    assert.equal(dropAt(row, active, 100, 410), undefined)
  })
}

test('above Cards side by side takes the nearest place in the same Column', () => {
  assert.equal(dropAt(row, 2, 100, 20), 1)
  assert.equal(dropAt(row, 1, 500, 20), 2)
  assert.equal(dropAt(row, 1, 625, 20), 2)
})

test('above Cards side by side goes to the end from elsewhere', () => {
  assert.equal(dropAt(row, ELSEWHERE, 100, 20), 'column')
})

test('between stacked Cards takes the nearer one’s place', () => {
  assert.equal(dropAt(stack, ELSEWHERE, 300, 152), 1)
  assert.equal(dropAt(stack, ELSEWHERE, 300, 158), 2)
})

test('beside stacked Cards, even the last, takes that Card’s place', () => {
  assert.equal(dropAt(stack, 1, 625, 200), 2)
  assert.equal(dropAt(stack, ELSEWHERE, 5, 200), 2)
})

test('around stacked Cards keeps the end below them and the top above them', () => {
  assert.equal(dropAt(stack, 2, 300, 20), 1)
  assert.equal(dropAt(stack, ELSEWHERE, 300, 20), 'column')
  assert.equal(dropAt(stack, 1, 300, 300), 'column')
})

/** The Column of `of`, as one that previews a drop at its end. */
const previewing = (of: ReturnType<typeof board>) => ({
  ...of,
  columns: of.columns.map((column) => ({ ...column, previewsEnd: true })),
})

test('past the Cards of a Column that previews its end, lands on the last one, marked so', () => {
  const end = { id: 3, data: { atEnd: true } }
  // The empty place beside the wrapped Card, and the space below it.
  assert.deepEqual(collisionAt(previewing(wrapped), 1, 500, 200), end)
  assert.deepEqual(collisionAt(previewing(wrapped), 1, 100, 300), end)
  // The last Card dragged past itself.
  assert.deepEqual(collisionAt(previewing(wrapped), 3, 500, 200), end)
})

test('marks no Card under or between the others as the end', () => {
  assert.equal(collisionAt(previewing(wrapped), 1, 100, 200)?.data?.atEnd, undefined)
  assert.equal(collisionAt(previewing(wrapped), 1, 100, 158)?.data?.atEnd, undefined)
})

test('past the Cards, a Card from elsewhere still lands on the Column', () => {
  assert.equal(dropAt(previewing(wrapped), ELSEWHERE, 500, 200), 'column')
  assert.equal(dropAt(previewing(row), ELSEWHERE, 100, 20), 'column')
  assert.equal(dropAt(previewing(row), 1, 300, 450), 'other')
})

test('goes to an empty Column as a whole', () => {
  assert.equal(dropAt(row, 1, 300, 450), 'other')
})

/** How far the preview moves the Card at `index` while the one at `activeIndex` is over another. */
function preview(rects: Rect[], activeIndex: number, overIndex: number, index: number) {
  const moved = cardSortingStrategy({
    rects,
    activeIndex,
    overIndex,
    index,
    activeNodeRect: rects[activeIndex],
  })
  return moved && [moved.x, moved.y, moved.scaleX, moved.scaleY]
}

test('previews a reorder side by side by moving the other Card sideways', () => {
  const rects = [rect(10, 50, 300, 100), rect(320, 50, 300, 100)]
  assert.deepEqual(preview(rects, 0, 1, 1), [-310, 0, 1, 1])
  assert.deepEqual(preview(rects, 1, 0, 0), [310, 0, 1, 1])
})

test('previews a reorder across wrapped rows by moving Cards between them', () => {
  const rects = [rect(10, 50, 300, 100), rect(320, 50, 300, 100), rect(10, 160, 300, 100)]
  assert.deepEqual(preview(rects, 0, 2, 1), [-310, 0, 1, 1])
  assert.deepEqual(preview(rects, 0, 2, 2), [310, -110, 1, 1])
})

test('previews wrapped rows of unlike height by the tallest Card of each new row', () => {
  const rects = [rect(10, 50, 300, 100), rect(320, 50, 300, 100), rect(10, 156, 300, 150)]
  // The tall Card first: the second row starts below it.
  assert.deepEqual(preview(rects, 2, 0, 0), [310, 0, 1, 1])
  assert.deepEqual(preview(rects, 2, 0, 1), [-310, 156, 1, 1])
  // The tall Card up from the second row, the first one down to it.
  assert.deepEqual(preview(rects, 0, 2, 1), [-310, 0, 1, 1])
  assert.deepEqual(preview(rects, 0, 2, 2), [310, -106, 1, 1])
})

test('previews a reorder of stacked Cards of unlike height without stretching them', () => {
  const rects = [rect(10, 50, 610, 100), rect(10, 156, 610, 150)]
  assert.deepEqual(preview(rects, 1, 0, 0), [0, 156, 1, 1])
  assert.deepEqual(preview(rects, 0, 1, 1), [0, -106, 1, 1])
})
