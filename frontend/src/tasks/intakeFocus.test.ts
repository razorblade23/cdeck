import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { focusInIntake, handOnFocus } from './intakeFocus.ts'

// A stand-in for the page: what is on it by the selector that finds it, and which has the focus.
const body = {}
type Find = (selector: string) => object | null
const page = { body, activeElement: body as object, querySelector: (() => null) as Find }
Object.assign(globalThis, { document: page })

afterEach(() => {
  page.activeElement = body
})

/** An element that takes the focus, unless it is out of sight; `ring`, as by keyboard. */
function element(inSight = true, ring = false) {
  const one = {
    scrolled: false,
    matches: (selector: string) => ring && selector === ':focus-visible',
    scrollIntoView() {
      one.scrolled = true
    },
    focus() {
      if (inSight) page.activeElement = one
    },
  }
  return one
}

function show(elements: Record<string, object>) {
  page.querySelector = (selector) => elements[selector] ?? null
}

const intake = (id: number) => `.board .intake-card[data-task-id="${id}"] .card-title`
const anywhere = (id: number) => `.board .card[data-task-id="${id}"] .card-title`
const NEXT_TAB = '.board .column-tab[data-tab="next"]'

test('the focus goes to the Card of the Task taken on', () => {
  const [own, other] = [element(), element()]
  show({ [intake(1)]: own, [intake(2)]: other, [anywhere(1)]: element() })
  assert.equal(focusInIntake(1, [2]), own)
  assert.equal(page.activeElement, own)
})

test('with that Card gone it goes to a neighbour, then to the Card where the Task is now', () => {
  const [neighbour, moved] = [element(), element()]
  show({ [intake(3)]: neighbour, [anywhere(1)]: moved })
  assert.equal(focusInIntake(1, [2, 3]), neighbour)
  show({ [anywhere(1)]: moved, '.board .intake-card .card-title': element() })
  assert.equal(focusInIntake(1), moved)
})

test('what is out of sight is passed over, down to Next', () => {
  const next = element()
  show({ [anywhere(1)]: element(false), [NEXT_TAB]: next })
  assert.equal(focusInIntake(1), next)
})

/** A list of Cards, by their Task ids, in the order they are shown. */
function cards(...ids: number[]) {
  const list = ids.map((id) => {
    const card = {
      title: element(),
      parentElement: { children: [] as object[] },
      contains: (node: object) => node === card.title,
      getAttribute: () => String(id),
    }
    return card
  })
  list.forEach((card) => (card.parentElement.children = list))
  return list
}

const drawn = () => new Promise((resolve) => queueMicrotask(() => resolve(null)))

/** The focused Card of Task 2 of 1, 2, 3 leaves the page, and with it those in `gone`. */
async function leave(gone: number[]) {
  const list = cards(1, 2, 3)
  list[1].title.focus()
  const cleanUp = handOnFocus(list[1] as unknown as Element, 2)
  cleanUp()
  page.activeElement = body // the browser, as the Card is taken out
  const left = [1, 3].filter((id) => !gone.includes(id))
  const titles = Object.fromEntries(left.map((id) => [intake(id), element()]))
  const tab = element()
  show({ ...titles, [NEXT_TAB]: tab })
  await drawn()
  return { titles, tab }
}

test('a focused Card that leaves hands the focus to the next one, else the one before', async () => {
  let shown = await leave([])
  assert.equal(page.activeElement, shown.titles[intake(3)])
  shown = await leave([3])
  assert.equal(page.activeElement, shown.titles[intake(1)])
  shown = await leave([1, 3])
  assert.equal(page.activeElement, shown.tab)
})

test('what is handed the focus is brought into view only where its ring shows', async () => {
  for (const ring of [true, false]) {
    const list = cards(1)
    list[0].title.focus()
    const cleanUp = handOnFocus(list[0] as unknown as Element, 1)
    cleanUp()
    page.activeElement = body
    const moved = element(true, ring)
    show({ [anywhere(1)]: moved })
    await drawn()
    assert.equal(page.activeElement, moved)
    assert.equal(moved.scrolled, ring)
  }
})

test('a Card without the focus moves nothing as it leaves', async () => {
  const list = cards(1, 2)
  const elsewhere = element()
  elsewhere.focus()
  show({ [intake(2)]: element() })
  handOnFocus(list[0] as unknown as Element, 1)()
  await drawn()
  assert.equal(page.activeElement, elsewhere)
})
