import assert from 'node:assert/strict'
import { test } from 'node:test'
import { keepsFirstRunForm, lit, openPlace, type Screen } from './navPlace.ts'

const wide = (path: string, screen: Screen | null = null) => lit(openPlace(path, screen, 3), false)
const phone = (path: string, screen: Screen | null = null) => lit(openPlace(path, screen, 1), true)

test('lights the button of the Desk, the Board and Workflows by the address', () => {
  for (const [path, control] of [
    ['/', 'desk'],
    ['/nowhere', 'desk'],
    ['/board', 'board'],
    ['/workflows', 'workflows'],
  ]) {
    assert.deepEqual(wide(path), { on: 'nav', control })
    assert.deepEqual(phone(path), { on: 'tabs', control })
  }
})

test("lights Desk for a Run in the Desk's panes, and nothing for one that fills the phone", () => {
  assert.deepEqual(lit(openPlace('/runs/4', null, 2), false), { on: 'nav', control: 'desk' })
  assert.deepEqual(wide('/runs/4'), { on: 'nav', control: 'desk' })
  assert.equal(phone('/runs/4'), null)
})

test('lights Inbox itself in the wide layout, and Menu with its row on a phone', () => {
  for (const path of ['/', '/board']) {
    assert.deepEqual(wide(path, 'inbox'), { on: 'nav', control: 'inbox' })
    assert.deepEqual(phone(path, 'inbox'), { on: 'menu', control: 'inbox' })
  }
})

test('lights More or Menu, with the row in it, for what has no button of its own', () => {
  for (const screen of ['newProject', 'editProject', 'archivedProjects', 'settings'] as const) {
    for (const path of ['/', '/board', '/runs/4']) {
      assert.deepEqual(wide(path, screen), { on: 'more', control: screen })
    }
    assert.deepEqual(phone('/board', screen), { on: 'menu', control: screen })
  }
})

test('lights nothing on the Focus view or a Terminal, which have bars of their own', () => {
  for (const path of ['/focus', '/tasks/3/terminal']) {
    assert.equal(wide(path), null)
    assert.equal(phone(path), null)
  }
})

test('the first Project form stays on screen on the Desk and the Board, and nowhere else', () => {
  for (const panes of [1, 2, 3] as const) {
    for (const path of ['/', '/board', '/nowhere']) assert.equal(keepsFirstRunForm(path, panes), true)
    for (const path of ['/workflows', '/focus', '/tasks/1/terminal']) {
      assert.equal(keepsFirstRunForm(path, panes), false)
    }
  }
  assert.equal(keepsFirstRunForm('/runs/4', 1), false)
  assert.equal(keepsFirstRunForm('/runs/4', 2), true)
  assert.equal(keepsFirstRunForm('/runs/4', 3), true)
})
