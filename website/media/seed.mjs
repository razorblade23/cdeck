// The Pantry sample Project: a recipe and shopping-list app, invented. Everything goes through
// cdeck's HTTP API, and its Runs are real Runs of a stand-in Agent (fake-claude), except the
// times, which are written into the throwaway database so that they read the same on every day.
import { execFileSync } from 'node:child_process'
import { copyFileSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { fileURLToPath } from 'node:url'

import seedDispatch from './seeds/dispatch.mjs'

const here = dirname(fileURLToPath(import.meta.url))

const REASONS = {
  trivial: 'A change in one place.',
  small: 'One screen or one function, with a clear end.',
  large: 'Several parts that each need their own change.',
}

export function api(url) {
  return async (method, path, body) => {
    const answer = await fetch(`${url}/api/${path}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
      signal: AbortSignal.timeout(20000),
    })
    const text = await answer.text()
    if (!answer.ok) throw new Error(`${method} ${path}: ${answer.status} ${text}`)
    return text ? JSON.parse(text) : null
  }
}

export async function until(what, check, seconds = 40) {
  const end = Date.now() + seconds * 1000
  for (;;) {
    const found = await check()
    if (found) return found
    if (Date.now() > end) throw new Error(`Timed out waiting for ${what}.`)
    await new Promise((ok) => setTimeout(ok, 100))
  }
}

/** Dispatches a Workflow on a Task, approving its text as it is. Returns the Run's id. */
export async function dispatch(call, task, workflow_id) {
  const { title, body } = await call('GET', `tasks/${task}`)
  return (await call('POST', `tasks/${task}/runs`, { workflow_id, approved: { title, body: body ?? '' } })).id
}

/** Waits until a Run is in one of the states, and stops if it Fails where that isn't one of them. */
export const reaches = (call, id, ...states) =>
  until(`Run ${id} to be ${states}`, async () => {
    const run = await call('GET', `runs/${id}`)
    if (run.state === 'failed' && !states.includes('failed'))
      throw new Error(`Run ${id} failed: ${JSON.stringify(run.steps.map((s) => s.failure_message))}`)
    return states.includes(run.state) && run
  })

const REPOSITORY = {
  'README.md': '# Pantry\n\nRecipes and the shopping list that comes from them.\n',
  'server/recipes.py': 'def scale(recipe, servings):\n    raise NotImplementedError\n',
  'server/lists.py': 'LISTS = {}\n',
  'web/recipe.html': '<main id="recipe"></main>\n',
  'web/list.html': '<main id="list"></main>\n',
  'docs/sync.md': 'Phones send their changes when they are back online.\n',
}

const KINDS = [
  { name: 'technical', description: 'Fixes and features an Agent can build.' },
  { name: 'human', description: 'Work for you: shop accounts, tasting, talking to people.' },
  { name: 'design', description: 'How a screen looks and behaves, decided before it is built.' },
  { name: 'docs', description: 'Help pages and notes for the people who cook with Pantry.' },
]
const AREAS = [
  { name: 'recipes', description: 'Recipes, servings and cooking steps.' },
  { name: 'shopping-list', description: 'The list you take to the shop.' },
  { name: 'sync', description: 'Keeping phones and the server in step.' },
]
const TRACKS = [
  { name: 'human', workflow: 'human', kinds: ['human'] },
  { name: 'large', workflow: 'split-and-build', efforts: ['large'] },
  { name: 'docs', workflow: 'quick-fix', kinds: ['docs'] },
  { name: 'sync', workflow: 'plan-first', areas: ['sync'] },
  { name: 'small', workflow: 'quick-fix', efforts: ['trivial', 'small'] },
  { name: 'default', workflow: 'plan-first' },
]

export const PARENT = 'Shared shopping lists'
export const GATE = 'Scale a recipe to any number of servings'
const SYNC = 'Sync ticked items between phones'

// The Child Tasks the Parent Run makes; `blocked_by` are places in this list.
const CHILDREN = [
  ['Store lists per household', 'Each list belongs to a household, not to one phone.'],
  ['Invite someone to a list with a link', 'A link that works once, for a week.', [0]],
  ['Show who added each item', 'A small initial beside every item.', [0]],
  ['Merge changes made offline', 'Two phones that edit the same list while offline.', [0]],
  ['Remove a person from a list', 'Their phone keeps nothing of the list.', [1, 3]],
  ['Tell the others when the list changes', 'One notification for a burst of changes.', [2]],
  ['Rename and archive lists', 'An archived list can be brought back.', [0]],
].map(([title, body, blocked_by]) => ({ title, body, ...(blocked_by && { blocked_by }) }))

const PLAN = `1. Add a servings field to the recipe page, from 1 to 20.
2. Scale every amount by servings / the recipe's own servings.
3. Round to what a kitchen scale can show, and leave "a pinch" as it is.`

const tool = (name, input) => [name, input]
const done = (summary) => ({ outcome: 'done', summary })

// What the stand-in Agent does for a prompt: the first entry whose `match` texts are all in it.
const AGENTS = [
  {
    match: ['write a short plan', GATE],
    says: [tool('Read', { file_path: 'server/recipes.py' }), tool('Grep', { pattern: 'servings' })],
    output: { plan: PLAN },
    turns: 7,
    usd: 0.18,
  },
  {
    match: ['Carry out this plan', GATE],
    pause: 0.9,
    says: [
      'Starting on the servings field.',
      tool('Read', { file_path: 'web/recipe.html' }),
      tool('Edit', { file_path: 'web/recipe.html' }),
      tool('Edit', { file_path: 'server/recipes.py' }),
      'Rounding amounts to what a kitchen scale can show.',
    ],
    holds: true,
  },
  {
    match: ['Split the Task below', PARENT],
    says: [tool('Read', { file_path: 'server/lists.py' })],
    output: { summary: CHILDREN.map((c, i) => `${i + 1}. ${c.title}`).join('\n'), tasks: CHILDREN },
  },
  ...[0, 1].map((i) => ({
    match: ['Build the Task below', CHILDREN[i].title],
    says: [tool('Edit', { file_path: 'server/lists.py' })],
    commit: { [`server/lists_${i}.py`]: `# ${CHILDREN[i].title}\n` },
    output: done(`${CHILDREN[i].title}: built and committed.`),
    usd: 0.42 + i / 10,
  })),
  {
    match: ['Build the Task below', CHILDREN[2].title],
    says: [tool('Read', { file_path: 'web/list.html' }), 'Adding the initial beside each item.'],
    holds: true,
  },
  {
    match: ['Build the Task below', CHILDREN[3].title],
    says: [tool('Read', { file_path: 'docs/sync.md' })],
    output: {
      outcome: 'needs_info',
      summary:
        'Two phones change the amount of the same item while offline. Which one wins?\n\nRecommended: the later change, and show the other amount under the item for a day.',
    },
  },
  {
    match: ['Build the Task below', CHILDREN[6].title],
    says: [tool('Edit', { file_path: 'server/lists.py' })],
    result: { subtype: 'error_max_turns', is_error: true },
    turns: 80,
    usd: 1.9,
  },
  {
    match: ['write a short plan', SYNC],
    says: [tool('Read', { file_path: 'docs/sync.md' })],
    output: { plan: '1. Send each tick as it happens.\n2. Keep it on the phone until the server has it.' },
    turns: 5,
    usd: 0.14,
  },
  {
    match: ['Carry out this plan', SYNC],
    says: [tool('Read', { file_path: 'docs/sync.md' }), 'Sending each tick as it happens.'],
    holds: true,
  },
  {
    match: ['Make this change', 'Crash when a recipe has no ingredients'],
    says: [tool('Edit', { file_path: 'server/recipes.py' })],
    commit: { 'server/empty.py': '# A recipe may have no ingredients.\n' },
  },
]

const git = (directory, ...args) =>
  execFileSync('git', ['-C', directory, ...args], {
    env: { ...process.env, GIT_AUTHOR_DATE: '2026-01-05T09:00:00Z', GIT_COMMITTER_DATE: '2026-01-05T09:00:00Z' },
  })

/**
 * Pantry as a Project of an empty cdeck: its repository, Workflows, Kinds, Areas and Tracks, and what
 * the stand-in `claude` does: in Runs (`agents`), and for the Handoff note of a Session (`notes`,
 * `{reply, note}`). Every sample (samples/) begins with it. Returns the API and `task`,
 * which adds a Task and keeps its id in `tasks`.
 */
export async function setUp({ url, root, configHome }, { files = REPOSITORY, agents = [], notes = [] }) {
  const call = api(url)
  const repository = join(root, 'home/projects/pantry')
  for (const [name, text] of Object.entries(files)) {
    mkdirSync(dirname(join(repository, name)), { recursive: true })
    writeFileSync(join(repository, name), text)
  }
  git(repository, 'init', '-q')
  git(repository, 'add', '-A')
  git(repository, 'commit', '-qm', 'Pantry')

  const hold = join(root, 'hold')
  writeFileSync(hold, '')
  writeFileSync(join(root, 'bin/behaviour.json'), JSON.stringify({ hold, agents, notes }))

  const workflows = join(configHome, 'cdeck/workflows')
  mkdirSync(workflows, { recursive: true })
  for (const name of readdirSync(join(here, 'pantry/workflows')))
    copyFileSync(join(here, 'pantry/workflows', name), join(workflows, name))

  const { id: project } = await call('POST', 'projects', { name: 'Pantry', working_dir: repository })
  await call('PATCH', `projects/${project}`, {
    parallel_sessions: true,
    kinds: KINDS,
    areas: AREAS,
    tracks: TRACKS,
    triage_workflow: 'triage',
  })

  const tasks = {}
  const task = async (title, column, { kind, effort, areas, labels = [], ...more } = {}) => {
    const { id } = await call('POST', `projects/${project}/tasks`, { title, column, ...more })
    tasks[title] = id
    if (kind) await call('PUT', `tasks/${id}/assessment`, { kind, effort, areas, reason: REASONS[effort] })
    for (const name of labels) await call('POST', `tasks/${id}/labels`, { name })
    return id
  }
  return { call, project, tasks, task, repository }
}

/** Fills an empty cdeck with Pantry. Returns `{ tasks: {title: id}, runs: {title: id} }`. */
export async function seed({ url, root, configHome, database }) {
  const { call, project, tasks, task } = await setUp({ url, root, configHome }, { agents: AGENTS })
  const is = (kind, effort, ...areas) => ({ kind, effort, areas })
  const feature = { labels: ['enhancement'] }
  const bug = { labels: ['bug'] }

  await task(PARENT, 'now', {
    ...is('technical', 'large', 'shopping-list', 'sync'),
    ...feature,
    body: 'A household shops from one list. Everyone in it can add and tick items, also in a shop with no signal.',
  })
  await task(GATE, 'now', {
    ...is('technical', 'small', 'recipes'),
    ...feature,
    body: 'A recipe for four should also work for two, or for twelve.',
  })
  await task(SYNC, 'next', { ...is('technical', 'small', 'sync'), ...feature })
  await task('Crash when a recipe has no ingredients', 'next', { ...is('technical', 'trivial', 'recipes'), ...bug })
  const aisles = await task('Sort the shopping list by aisle', 'next', {
    ...is('design', 'small', 'shopping-list'),
    ...feature,
  })
  await task('Remember the aisle order of each shop', 'next', {
    ...is('technical', 'small', 'shopping-list'),
    blocked_by: [aisles],
  })
  await task('Import a recipe from a web page', 'next', { ...is('technical', 'large', 'recipes'), ...feature })
  await task('Cook six recipes and check the timings', 'next', is('human', 'small', 'recipes'))
  await task('Cooking mode that keeps the screen on', 'later', is('design', 'small', 'recipes'))
  await task('Write the help page for households', 'later', is('docs', 'small', 'shopping-list'))
  await task('Two phones show different amounts', 'later', { ...bug })
  await task('Scan a barcode to add an item', 'later', {})
  await task('Ask testers which shops they use', 'done', is('human', 'trivial', 'shopping-list'))
  await task('Tick items with a swipe', 'done', { ...is('technical', 'small', 'shopping-list'), ...feature })
  await task('Dark theme for the kitchen at night', 'done', is('design', 'small', 'recipes'))

  await seedDispatch({ call, tasks })

  const finish = (title) => call('POST', `tasks/${tasks[title]}/move`, { column: 'done', position: 0 })

  const runs = {}
  const runsOf = async (id) => call('GET', `tasks/${id}/runs`)
  const begin = async (title, workflow_id) => (runs[title] = await dispatch(call, tasks[title], workflow_id))

  await begin('Crash when a recipe has no ingredients', 'quick-fix')
  await reaches(call, runs['Crash when a recipe has no ingredients'], 'completed')
  await finish('Crash when a recipe has no ingredients')
  await begin(PARENT, 'split-and-build')
  await reaches(call, runs[PARENT], 'at_gate')
  await call('POST', `runs/${runs[PARENT]}/answer`, { answer: 'go' })
  await reaches(call, runs[PARENT], 'at_join')
  const state = async (title) => (await runsOf(tasks[title]))[0]?.state
  for (const child of await call('GET', `projects/${project}/tasks`))
    tasks[child.title] ??= child.id
  const expected = ['completed', 'completed', 'running', 'asking', 'queued', 'queued', 'failed']
  for (const [i, child] of CHILDREN.entries()) {
    await until(`"${child.title}" to be ${expected[i]}`, async () => (await state(child.title)) === expected[i])
    runs[child.title] = (await runsOf(tasks[child.title]))[0].id
  }
  await finish(CHILDREN[0].title)
  await finish(CHILDREN[1].title)
  await begin(SYNC, 'plan-first')
  await reaches(call, runs[SYNC], 'at_gate')
  await call('POST', `runs/${runs[SYNC]}/answer`, { answer: 'build' })
  await reaches(call, runs[SYNC], 'running')
  await begin(GATE, 'plan-first')
  await reaches(call, runs[GATE], 'at_gate')

  age(database, tasks, runs)
  return { project, tasks, runs }
}

// How long ago, in minutes, each Run began what it last did.
const AGO = {
  [GATE]: 12,
  [PARENT]: 96,
  [SYNC]: 7,
  'Crash when a recipe has no ingredients': 1500,
  [CHILDREN[0].title]: 71,
  [CHILDREN[1].title]: 48,
  [CHILDREN[2].title]: 9,
  [CHILDREN[3].title]: 34,
  [CHILDREN[6].title]: 55,
}

export function age(path, tasks, runs, agos = AGO) {
  const db = new DatabaseSync(path)
  db.exec('pragma busy_timeout = 10000')
  const ago = (minutes) => new Date(Date.now() - minutes * 60000).toISOString().replace('T', ' ').replace('Z', '000')
  // The Assessments came through the API as yours; they read as a Triage's.
  for (const table of ['task', 'run'])
    db.prepare(`update ${table} set assessment_source = 'triage' where assessment_source is not null`).run()
  const columns = (table) => db.prepare(`pragma table_info(${table})`).all().map((c) => c.name)
  const set = (table, where, id, values) => {
    const known = columns(table)
    for (const [name, value] of Object.entries(values))
      if (known.includes(name))
        db.prepare(`update ${table} set ${name} = ? where ${where} = ? and ${name} is not null`).run(value, id)
  }
  // Tasks: a few days old, a little apart, in the order they were made.
  Object.values(tasks).forEach((id, i) =>
    set('task', 'id', id, { created_at: ago(4 * 1440 - i * 37), updated_at: ago(3 * 1440 - i * 37) }),
  )
  for (const [title, id] of Object.entries(runs)) {
    const minutes = agos[title] ?? 40
    set('run', 'id', id, {
      created_at: ago(minutes + 6),
      approved_at: ago(minutes + 6),
      finished_at: ago(minutes),
    })
    const steps = db.prepare('select id from step where run_id = ? order by position').all(id)
    steps.forEach((step, i) => {
      // Each Step ends a little before the next begins; the last began `minutes` ago.
      const start = minutes + (steps.length - 1 - i) * 3
      set('step', 'id', step.id, { started_at: ago(start), finished_at: ago(Math.max(start - 2, 0)) })
      set('attempt', 'step_id', step.id, { started_at: ago(start), finished_at: ago(Math.max(start - 2, 0)) })
    })
  }
  db.close()
}

/** Ends every Run that is still going, so that no stand-in Agent is left behind. */
export async function endRuns({ url, database }) {
  const call = api(url)
  const db = new DatabaseSync(database)
  const unfinished = db
    .prepare("select id from run where state in ('queued', 'running', 'at_gate', 'at_join', 'asking') order by parent_run_id is null desc")
    .all()
  const supervisors = db.prepare('select supervisor_pid as pid from attempt where supervisor_pid is not null').all()
  db.close()
  for (const { id } of unfinished)
    await call('POST', `runs/${id}/cancel`).catch(() => {})
  const alive = ({ pid }) => {
    try {
      process.kill(pid, 0)
      return true
    } catch {
      return false
    }
  }
  await until('the stand-in Agents to end', () => !supervisors.some(alive), 20)
}
