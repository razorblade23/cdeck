import assert from 'node:assert/strict'
import { test } from 'node:test'
import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { intakeButtons, readState, textKey } from './intake.ts'
import { keptTextQueries, readsAgainByCheck, uncheckedLine } from './keptText.ts'

type Sheet = { kept: boolean; approved: { title: string; body: string } }

const sheetOf = (body: string, kept: boolean): Sheet => ({
  kept,
  approved: { title: 'Issue 2', body },
})
const failure = (reason: string, message: string) => Object.assign(new Error(message), { reason })
const notOpen = failure('issue_not_open', 'Issue #2 is not open, so no Run can begin on it.')
const unreachable = failure('github_unreadable', 'GitHub did not answer.')

/** Waits until something holds, for a second at most. */
async function until(holds: () => boolean) {
  for (let tries = 0; !holds(); tries++) {
    assert.ok(tries < 200, 'It never came to hold.')
    await new Promise((resolve) => setTimeout(resolve, 5))
  }
}

/** The two readings of one Task, wired as the panel wires them, with the server in your hands. */
function opened() {
  const client = new QueryClient()
  const asked: { path: string; answer: (sheet: Sheet) => void; fail: (error: Error) => void }[] = []
  const queries = keptTextQueries<Sheet>({
    client,
    key: ['take-on', 7],
    taskId: 7,
    get: (path) =>
      new Promise<Sheet>((answer, fail) => {
        asked.push({ path, answer, fail })
      }),
  })
  const sheet = new QueryObserver<Sheet>(client, queries.sheet)
  const check = new QueryObserver<Sheet>(client, queries.check(sheet.getCurrentResult()))
  const stopSheet = sheet.subscribe((result) => check.setOptions(queries.check(result)))
  const stopCheck = check.subscribe(() => {})
  const now = () => ({ sheet: sheet.getCurrentResult(), check: check.getCurrentResult() })
  /** Where the panel is, having been shown the text `seen`. */
  const panel = (seen: Sheet) => {
    const { data, isFetching, isError } = now().sheet
    const state = readState({
      loaded: data !== undefined && !isFetching && !isError,
      matches: true,
      key: data ? textKey(data.approved) : null,
      seen: textKey(seen.approved),
    })
    const can = intakeButtons({ take_on: null }, { state, canTurnDown: true, pending: false })
    return { state, takeOn: can.takeOn, line: uncheckedLine(now().sheet, now().check) }
  }
  const close = () => {
    stopSheet()
    stopCheck()
    client.clear()
  }
  return { client, queries, asked, now, panel, close }
}

/** Opened, and answered with the kept text, whose check is then on its way. */
async function openedFromKept() {
  const page = opened()
  await until(() => page.asked.length === 1)
  const kept = sheetOf('Body.', true)
  page.asked[0].answer(kept)
  await until(() => page.asked.length === 2)
  return { ...page, kept }
}

test('a kept text is shown with Take on usable while it is checked against GitHub', async () => {
  const page = await openedFromKept()

  assert.deepEqual(
    page.asked.map((one) => one.path),
    ['/tasks/7/take-on', '/tasks/7/take-on?check=true'],
  )
  assert.equal(page.now().check.isFetching, true)
  assert.deepEqual(page.panel(page.kept), { state: 'ready', takeOn: true, line: null })
  page.close()
})

test('a text that was read from GitHub is not checked', async () => {
  const page = opened()
  await until(() => page.asked.length === 1)
  page.asked[0].answer(sheetOf('Body.', false))
  await until(() => page.now().sheet.data !== undefined)

  assert.equal(page.now().check.fetchStatus, 'idle')
  assert.equal(page.asked.length, 1)
  page.close()
})

test('the same text after the check changes nothing on screen', async () => {
  const page = await openedFromKept()
  const shown = page.now().sheet.data!.approved

  page.asked[1].answer(sheetOf('Body.', false))
  await until(() => page.now().sheet.data?.kept === false)

  assert.equal(page.now().sheet.data!.approved, shown)
  assert.deepEqual(page.panel(page.kept), { state: 'ready', takeOn: true, line: null })
  page.close()
})

test('a newer text replaces the kept one, and turns Take on off until it is read', async () => {
  const page = await openedFromKept()

  page.asked[1].answer(sheetOf('Do that.', false))
  await until(() => page.now().sheet.data?.approved.body === 'Do that.')

  assert.deepEqual(page.panel(page.kept), { state: 'changed', takeOn: false, line: null })
  page.close()
})

test('a check that fails leaves the kept text usable, and says that it was not checked', async () => {
  const page = await openedFromKept()

  page.asked[1].fail(unreachable)
  await until(() => page.now().check.isError)

  assert.equal(page.now().sheet.data?.approved.body, 'Body.')
  assert.deepEqual(page.panel(page.kept), {
    state: 'ready',
    takeOn: true,
    line: 'Could not check this text against GitHub: GitHub did not answer.',
  })
  page.close()
})

test('checking once more after a failure takes the line away, and brings the newer text', async () => {
  const page = await openedFromKept()
  page.asked[1].fail(unreachable)
  await until(() => page.now().check.isError)

  void page.client.refetchQueries({ queryKey: page.queries.check(page.now().sheet).queryKey })
  await until(() => page.asked.length === 3)
  assert.equal(page.panel(page.kept).line, null)
  page.asked[2].answer(sheetOf('Do that.', false))

  await until(() => page.now().sheet.data?.approved.body === 'Do that.')
  assert.equal(page.panel(page.kept).state, 'changed')
  page.close()
})

test('a check that finds the Issue closed reads it as a closed one is, with Take on off', async () => {
  const page = await openedFromKept()

  page.asked[1].fail(notOpen)
  await until(() => page.asked.length === 3)
  assert.equal(page.asked[2].path, '/tasks/7/take-on')
  page.asked[2].fail(notOpen)
  await until(() => page.now().sheet.isError)

  assert.equal(page.now().sheet.error, notOpen)
  assert.deepEqual(page.panel(page.kept), { state: 'loading', takeOn: false, line: null })
  page.close()
})

test('a text read from GitHub before is read from there again, not from what is kept', async () => {
  const page = opened()
  await until(() => page.asked.length === 1)
  page.asked[0].answer(sheetOf('Body.', false))
  await until(() => page.now().sheet.data !== undefined)

  void page.client.refetchQueries({ queryKey: page.queries.sheet.queryKey, exact: true })
  await until(() => page.asked.length === 2)

  assert.equal(page.asked[1].path, '/tasks/7/take-on?check=true')
  page.close()
})

test('reading again checks a kept text, and reads any other anew', () => {
  const sheet = { data: sheetOf('Body.', true), isPlaceholderData: false, error: null }

  assert.equal(readsAgainByCheck(sheet), true)
  assert.equal(readsAgainByCheck({ ...sheet, data: sheetOf('Body.', false) }), false)
  // Another Task's text standing in, a closed Issue and nothing read yet.
  assert.equal(readsAgainByCheck({ ...sheet, isPlaceholderData: true }), false)
  assert.equal(readsAgainByCheck({ ...sheet, error: notOpen }), false)
  assert.equal(readsAgainByCheck({ ...sheet, data: undefined }), false)
})

test('a check answered after the Task was closed leaves no text behind for the next opening', async () => {
  const page = await openedFromKept()
  page.client.removeQueries({ queryKey: page.queries.sheet.queryKey, exact: true })

  page.asked[1].answer(sheetOf('Do that.', false))
  await until(() => page.now().check.data !== undefined)

  assert.equal(page.client.getQueryData(page.queries.sheet.queryKey), undefined)
  page.close()
})
