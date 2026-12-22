import assert from 'node:assert/strict'
import { test } from 'node:test'
import { copyName } from './copyName.ts'

test("a copy is named by the file and the Project's name in lower case", () => {
  assert.equal(copyName('small', 'VortexTeamMonorepo'), 'small-vortexteammonorepo')
})

test('each run of characters a file name may not have becomes one dash', () => {
  assert.equal(copyName('small', 'Vortex Team / Web'), 'small-vortex-team-web')
  assert.equal(copyName('small', 'Čarli (2)'), 'small-arli-2')
})

test('dots, underscores and digits are kept', () => {
  assert.equal(copyName('small', 'my_app.v2'), 'small-my_app.v2')
})

test('no dash is left at either end of the Project part', () => {
  assert.equal(copyName('small', ' (web) '), 'small-web')
  assert.equal(copyName('small', '-web-'), 'small-web')
})

test('a name with nothing usable in it gives a plain copy', () => {
  assert.equal(copyName('small', 'Жуж !'), 'small-copy')
  assert.equal(copyName('small', '---'), 'small-copy')
})
