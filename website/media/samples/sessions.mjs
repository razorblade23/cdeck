// Pantry with Sessions: the same app at work by hand, where samples of the main one (seed.mjs) are
// at work in Runs. Its Sessions, and its one Run, replay what real Agents did (recordings/). The
// recorder (record.mjs) makes the same Tasks in the same order, so that a `T-12` on a recorded
// screen is that Task here too.
import { execFileSync } from 'node:child_process'
import { copyFileSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { fileURLToPath } from 'node:url'

import { age, setUp, until } from '../seed.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const media = join(here, '..')

export const COOK = 'Show cooking times in hours and minutes'
export const UNITS = 'Give every ingredient a unit'
export const SORT = 'Put the shopping list in a useful order'
export const PRINT = 'Print a recipe on one page'
export const PRINT_PARTS = [
  'Put the name, servings and time at the top',
  'Line up the amounts of the ingredients',
  'Number the cooking steps',
]
export const STOCK = 'Know what is in the pantry'
export const STOCK_PARTS = [
  'Count what is in the pantry',
  'Warn about food that goes off soon',
  'Leave what we have off the shopping list',
]
export const SUGGEST = 'Suggest a recipe for tonight'

const feature = { labels: ['enhancement'] }
const is = (kind, effort, ...areas) => ({ kind, effort, areas })

/** The Project's repository, as `{path: text}`. */
export function files() {
  const root = join(here, 'repository')
  return Object.fromEntries(
    readdirSync(root, { recursive: true })
      .map((name) => join(root, name))
      .filter((path) => statSync(path).isFile() && !path.includes('__pycache__'))
      .map((path) => [relative(root, path), readFileSync(path, 'utf8')]),
  )
}

/** Makes the Tasks. Their order gives their numbers, which the recordings show. */
export async function makeTasks(task) {
  await task('Tick items with a swipe', 'done', { ...is('technical', 'small', 'shopping-list'), ...feature })
  await task('Dark theme for the kitchen at night', 'done', is('design', 'small', 'recipes'))
  await task('Add up the same ingredient of two recipes', 'done', is('technical', 'small', 'shopping-list'))
  await task('Read recipes from a file', 'done', is('technical', 'trivial', 'recipes'))

  await task(COOK, 'next', {
    ...is('technical', 'trivial', 'recipes'),
    body: 'A stew says `150 min`. It should say `2 h 30 min`. Under an hour it stays in minutes, and a full hour has no minutes: `1 h`.',
  })
  await task(UNITS, 'next', {
    ...is('technical', 'trivial', 'recipes'),
    body: 'Some ingredients in `data/recipes.json` have no unit. `python3 scripts/add_units.py` gives them one. Read the script, run it as it is, then check the file, run the tests and commit.',
  })
  await task(SORT, 'next', {
    ...is('technical', 'small', 'shopping-list'),
    ...feature,
    body: 'The shopping list comes in the order of the recipes, so you walk through the shop twice.\n\nAsk me which order I want before you build it. Give me three to choose from.',
  })
  const print = await task(PRINT, 'next', {
    ...is('technical', 'small', 'recipes'),
    ...feature,
    body: 'A recipe as plain text for the printer, in a new `server/printing.py`. Its Child Tasks, T-9, T-10 and T-11, build it in parts.\n\nWork through them in that order. For each one: read it with `cdeck task show`, build it with one test, run the tests, commit, then finish it with `cdeck task finish` before you begin the next.',
  })
  const parts = [
    'One line such as `Pancakes, serves 2, 20 min`, a line of `=` as long as it, and an empty line.',
    'One ingredient on a line, the amounts and units right-aligned in a column, such as ` 150 g  flour`.',
    'Each step on a line of its own: `1. Whisk everything.`',
  ]
  for (const [i, title] of PRINT_PARTS.entries())
    await task(title, 'later', { ...is('technical', 'trivial', 'recipes'), parent_id: print, body: parts[i] })
  const stock = await task(STOCK, 'next', {
    ...is('technical', 'large', 'shopping-list'),
    ...feature,
    body: 'Pantry should know what is at home, so that nobody buys a third jar of cumin.',
  })
  const pieces = [
    'A new `server/stock.py` with `add(stock, name, amount)` and `take(stock, name, amount)`. A stock is a dict of names and amounts. Taking more than there is raises a `ValueError` that says how much is left.',
    'A new `server/expiry.py` with `goes_off_soon(items, today, days=3)`: the items whose `best_before` date is within that many days, the most urgent first. Items without a date are left out.',
    'In `server/lists.py`, `shopping_list(recipes, stock)` takes off what is at home. An item we have enough of is left out. Without a stock it works as before.',
  ]
  for (const [i, title] of STOCK_PARTS.entries())
    await task(title, 'later', { ...is('technical', 'small', 'shopping-list'), parent_id: stock, body: pieces[i] })
  await task(SUGGEST, 'next', {
    ...is('technical', 'small', 'recipes'),
    ...feature,
    body: 'Add `suggest(recipes, at_home)` in `server/recipes.py`: the recipes with the fewest missing ingredients first, and the quicker one first where two miss as many. `at_home` is a set of names.',
  })
  await task('Import a recipe from a web page', 'later', { ...is('technical', 'large', 'recipes'), ...feature })
  await task('Cook six recipes and check the timings', 'later', is('human', 'small', 'recipes'))
  await task('Write the help page for households', 'later', is('docs', 'small', 'shopping-list'))
}

const recording = (name) => join(media, 'recordings', `${name}.json`)

// Each Session, where its recording stands when a shot says nothing else, and for how many minutes
// it has been going and in its state. The last is at the top of Now.
const SESSIONS = [
  { task: PRINT, recording: 'child-tasks', to: 'working', minutes: 9, state: 9 },
  { task: SORT, recording: 'question', to: 'needs_input', minutes: 12, state: 11 },
  { task: UNITS, recording: 'permission', to: 'needs_input', minutes: 4, state: 3 },
  { task: COOK, recording: 'cook-times', to: 'ready', minutes: 21, state: 19 },
]
// The sample `parallel` has these instead: three at once on the Child Tasks of one Parent Task.
export const PARALLEL = [
  { task: STOCK_PARTS[2], recording: 'parallel-3', to: 'working', minutes: 2, state: 2 },
  { task: STOCK_PARTS[1], recording: 'parallel-2', to: 'working', minutes: 3, state: 3 },
  { task: STOCK_PARTS[0], recording: 'parallel-1', to: 'working', minutes: 4, state: 4 },
]

/** Asks a Session's replay to be somewhere else in a recording (replay.py). */
export function replay(root, tasks, { task, recording: name, ...more }) {
  const wanted = { recording: recording(name ?? [...SESSIONS, ...PARALLEL].find((s) => s.task === task).recording), ...more }
  mkdirSync(join(root, 'replay'), { recursive: true })
  writeFileSync(join(root, 'replay', `${tasks[task]}.json`), JSON.stringify(wanted))
}

export async function seed({ url, root, configHome, database }, sessions = SESSIONS, stopped = []) {
  const read = (name) => JSON.parse(readFileSync(recording(name), 'utf8'))
  const run = read('run')
  const notes = stopped.map((session) => {
    const { events, handoff } = read(session.recording)
    return { reply: events.findLast((e) => e[1] === 'state' && e[2] === 'ready')[3], note: handoff }
  })
  const made = await setUp({ url, root, configHome }, { files: files(), agents: run.agents, notes })
  const { call, tasks, project } = made
  const workflows = join(configHome, 'cdeck/workflows')
  for (const name of readdirSync(join(here, 'workflows'))) copyFileSync(join(here, 'workflows', name), join(workflows, name))
  await makeTasks(made.task)

  const body = (await call('GET', `tasks/${tasks[SUGGEST]}`)).body
  const { id } = await call('POST', `tasks/${tasks[SUGGEST]}/runs`, {
    workflow_id: 'plan-build-check',
    approved: { title: SUGGEST, body },
  })
  const reaches = (state) =>
    until(`the recorded Run to be ${state}`, async () => (await call('GET', `runs/${id}`)).state === state)
  await reaches('at_gate')
  await call('POST', `runs/${id}/answer`, { answer: 'build' })
  await reaches('completed')

  const open = async (those) => {
    for (const { task, to } of those) {
      replay(root, tasks, { task, to })
      await call('POST', `tasks/${tasks[task]}/start`, { model: 'sonnet' })
    }
    await until('the Sessions to report', async () => {
      const live = await call('GET', 'sessions')
      return those.every(({ task, to }) => live.some((s) => s.task_title === task && s.session_state === (typeof to === 'number' ? 'working' : to)))
    })
  }
  for (const session of stopped) {
    await open([session])
    const task = `tasks/${tasks[session.task]}`
    await call('POST', `${task}/stop`)
    await until('its Handoff note', async () => (await call('GET', task)).handoff_note?.is_excerpt === false)
    await call('POST', `${task}/move`, { column: 'next', position: 0 })
    // The replay changes no file, so what its last words say it committed is made here.
    const { worktree_path } = await call('GET', task)
    execFileSync('git', ['-C', worktree_path, 'commit', '-q', '--allow-empty', '-m', session.task])
    ageNote(database, tasks[session.task], session.minutes)
  }
  await open(sessions)
  for (const session of sessions) await ageSession(tasks[session.task], session)
  age(database, tasks, { [SUGGEST]: id }, { [SUGGEST]: 42 })
  return { project, tasks, runs: { [SUGGEST]: id } }
}

function ageNote(path, id, minutes) {
  const db = new DatabaseSync(path)
  db.exec('pragma busy_timeout = 10000')
  const at = new Date(Date.now() - minutes * 60000).toISOString().replace('T', ' ').replace('Z', '000')
  db.prepare('update task set handoff_at = ? where id = ?').run(at, id)
  db.close()
}

// When a Session began and when its state did are options of its tmux pane (docs/adr/0005).
function ageSession(id, { minutes, state }) {
  const tmux = (...args) => execFileSync('tmux', args, { encoding: 'utf8' }).trim()
  const target = `=task-${id}:`
  const ago = (n) => Math.floor(Date.now() / 1000) - n * 60
  const [now] = tmux('display-message', '-p', '-t', target, '#{@cdeck_state}').split(':')
  tmux('set-option', '-p', '-t', target, '@cdeck_state', `${now}:${ago(state)}`)
  tmux('set-option', '-p', '-t', target, '@cdeck_started', String(ago(minutes)))
}
