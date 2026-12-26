// Pantry with two finished Runs, for the pages of single Steps: one that went through both Passes of
// a Repeat, and a Parent Run that combined its Child Runs.
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { age, setUp, until } from '../seed.mjs'

const here = dirname(fileURLToPath(import.meta.url))

export const REVIEWED = 'Tick items with a swipe'
export const COMBINED = 'Plan the meals of a week'

const CHILDREN = [
  { title: 'Store the plan', body: 'Seven days, a recipe or nothing on each.' },
  { title: 'Drag a recipe onto a day', body: 'Also from one day to another.', blocked_by: [0] },
  { title: 'Print the plan', body: 'One page for the fridge.' },
]

const commit = (file) => ({
  says: [['Edit', { file_path: file }]],
  commit: { [file]: '# Work of the sample.\n' },
})

const AGENTS = [
  { match: ['Build this Task and commit', REVIEWED], ...commit('web/swipe.js'), usd: 0.52 },
  {
    match: ['This is Pass 1', REVIEWED],
    says: [['Read', { file_path: 'web/swipe.js' }]],
    output: { verdict: 'fix', brief: 'A swipe can’t be undone. Show Undo for five seconds after one.' },
    usd: 0.17,
  },
  {
    match: ['Fix what the review found', 'undone'],
    ...commit('web/undo.js'),
    output: { summary: 'Undo shows for five seconds after a swipe.' },
    usd: 0.24,
  },
  {
    match: ['This is Pass 2', REVIEWED],
    says: [['Read', { file_path: 'web/undo.js' }]],
    output: { verdict: 'clean', brief: '' },
    usd: 0.15,
  },
  {
    match: ['Split the Task below', COMBINED],
    says: [['Read', { file_path: 'server/recipes.py' }]],
    output: { summary: CHILDREN.map((c, i) => `${i + 1}. ${c.title}`).join('\n'), tasks: CHILDREN },
  },
  ...CHILDREN.map(({ title }, i) => ({
    match: ['Build the Task below', title],
    ...commit(`server/plan_${i}.py`),
    output: { outcome: 'done', summary: `${title}: built and committed.` },
    usd: 0.31 + i / 10,
  })),
]

export async function seed({ url, root, configHome, database }) {
  const { call, project, tasks, task } = await setUp({ url, root, configHome }, { agents: AGENTS })
  // `split-and-build` as the Combine page extends it.
  const workflows = join(configHome, 'cdeck/workflows')
  const split = readFileSync(join(here, '../pantry/workflows/split-and-build.yaml'), 'utf8')
  writeFileSync(
    join(workflows, 'split-and-combine.yaml'),
    split
      .replace('name: split-and-build', 'name: split-and-combine')
      .replace('  - id: report\n', '  - id: together\n    type: combine\n    join: wait\n\n  - id: report\n'),
  )

  const feature = { labels: ['enhancement'] }
  await task(REVIEWED, 'next', { kind: 'technical', effort: 'small', areas: ['shopping-list'], ...feature })
  await task(COMBINED, 'next', { kind: 'technical', effort: 'large', areas: ['recipes'], ...feature })

  const runs = {}
  const dispatch = async (title, workflow_id) => {
    const body = (await call('GET', `tasks/${tasks[title]}`)).body ?? ''
    const run = await call('POST', `tasks/${tasks[title]}/runs`, { workflow_id, approved: { title, body } })
    runs[title] = run.id
  }
  const reaches = (title, state) =>
    until(`the Run of "${title}" to be ${state}`, async () => {
      const run = await call('GET', `runs/${runs[title]}`)
      if (run.state === 'failed') throw new Error(JSON.stringify(run.steps.map((s) => s.failure_message)))
      return run.state === state
    })
  await dispatch(REVIEWED, 'review-and-fix')
  await dispatch(COMBINED, 'split-and-combine')
  await reaches(COMBINED, 'at_gate')
  await call('POST', `runs/${runs[COMBINED]}/answer`, { answer: 'go' })
  await reaches(COMBINED, 'completed')
  await reaches(REVIEWED, 'completed')
  for (const child of await call('GET', `projects/${project}/tasks`)) {
    if (!CHILDREN.some(({ title }) => title === child.title)) continue
    tasks[child.title] = child.id
    runs[child.title] = (await call('GET', `tasks/${child.id}/runs`))[0].id
  }
  age(database, tasks, runs)
  return { project, tasks, runs }
}
