// Pantry with the Runs a reader of the tutorial gets: one file, `plan-and-build`, that grows from
// stage to stage (../tutorial/), each stage's version of it run on a Task.
import { copyFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { age, setUp, until } from '../seed.mjs'

const here = dirname(fileURLToPath(import.meta.url))

const TIMES = 'Show cooking times in hours and minutes'
const PLURALS = 'Write "1 egg" and "2 eggs"'
const BLANK = 'Ignore empty lines in an imported recipe'
const SEARCH = 'Find recipes without typing accents'

const TEST = `import unittest

from server.times import spell


class Times(unittest.TestCase):
    def test_under_an_hour(self):
        self.assertEqual(spell(40), "40 min")
`

const FILES = {
  '.gitignore': '__pycache__/\n',
  'README.md': '# Pantry\n\nRecipes and the shopping list that comes from them.\n',
  'server/__init__.py': '',
  'server/times.py': 'def spell(minutes):\n    return f"{minutes} min"\n',
  'tests/__init__.py': '',
  'tests/test_times.py': TEST,
}

const HOURS = `def spell(minutes):
    hours, rest = divmod(minutes, 60)
    return " ".join([f"{hours} h"] * bool(hours) + [f"{rest} min"] * bool(rest)HOLE)
`
const FULL_HOUR = `${TEST}
    def test_a_full_hour(self):
        self.assertEqual(spell(60), "1 h")
`

const plan = (title, text) => ({
  match: ['write a short plan', title],
  says: [['Read', { file_path: 'server/times.py' }], ['Read', { file_path: 'tests/test_times.py' }]],
  output: { plan: text },
  turns: 5,
  usd: 0.14,
})
const build = (title, file) => ({
  match: ['Carry out this plan', title],
  says: [['Edit', { file_path: file }]],
  commit: { [file]: '# Work of the sample.\n' },
  usd: 0.46,
})
const review = (title, pass, verdict, findings = '') => ({
  match: ['Review the commits', `This is Pass ${pass}`, title],
  says: [['Bash', { command: 'git diff main...HEAD' }]],
  output: { verdict, findings },
  usd: 0.17,
})

const AGENTS = [
  plan(
    TIMES,
    '1. In server/times.py, split the minutes into hours and minutes.\n2. Leave out a part that is 0, so 60 reads "1 h".\n3. Test 40, 60 and 150 minutes.',
  ),
  {
    // Its own test fails, so cdeck sends an Agent back once.
    match: ['Carry out this plan', TIMES],
    says: [['Edit', { file_path: 'server/times.py' }], ['Edit', { file_path: 'tests/test_times.py' }]],
    commit: {
      'server/times.py': HOURS.replace(' * bool(rest)HOLE', ''),
      'tests/test_times.py': FULL_HOUR,
    },
    usd: 0.46,
  },
  {
    match: ['python3 -m unittest', TIMES],
    says: [['Edit', { file_path: 'server/times.py' }]],
    commit: { 'server/times.py': HOURS.replace('HOLE', '') },
    output: { outcome: 'fixed', summary: 'A full hour no longer shows 0 min.', questions: '' },
    usd: 0.11,
  },
  plan(PLURALS, 'Add the plural to each unit and pick it by the amount.'),
  build(PLURALS, 'server/plurals.py'),
  {
    match: ['Fix what the review found', PLURALS],
    says: [['Edit', { file_path: 'server/plurals.py' }]],
    commit: { 'server/plurals.py': '# Half an egg is not plural.\n' },
    usd: 0.2,
  },
  review(PLURALS, 1, 'fix', '0.5 is shown as "0.5 eggs".'),
  review(PLURALS, 2, 'clean'),
  plan(BLANK, 'Skip lines that hold only spaces before a recipe is read.'),
  build(BLANK, 'server/blank.py'),
  review(BLANK, 1, 'clean'),
  plan(SEARCH, 'Compare names without their accents.'),
  build(SEARCH, 'server/search.py'),
  review(SEARCH, 1, 'clean'),
]

export async function seed({ url, root, configHome, database }) {
  const { call, project, tasks, task } = await setUp({ url, root, configHome }, { files: FILES, agents: AGENTS })
  // No Assessments: a reader who begins here has no Triage yet.
  // A reader runs the first three stages on one Task. Here each has its own, of the same title, so that
  // no picture shows a list of earlier Runs with their dates.
  const body = 'A stew says 150 min. It should say 2 h 30 min.'
  const times = []
  for (let i = 0; i < 3; i++) times.push(await task(TIMES, 'next', { body }))
  for (const title of [PLURALS, BLANK, SEARCH]) await task(title, 'next')

  const runs = {}
  const stage = async (name, file, task, answer) => {
    copyFileSync(join(here, '../tutorial', `${file}.yaml`), join(configHome, 'cdeck/workflows/plan-and-build.yaml'))
    const { title, body } = await call('GET', `tasks/${task}`)
    const { id } = await call('POST', `tasks/${task}/runs`, {
      workflow_id: 'plan-and-build',
      approved: { title, body: body ?? '' },
    })
    runs[name] = id
    const reaches = (state) =>
      until(`stage ${name} to be ${state}`, async () => {
        const run = await call('GET', `runs/${id}`)
        if (run.state === 'failed') throw new Error(JSON.stringify(run.steps.map((s) => s.failure_message)))
        return run.state === state
      })
    if (answer) {
      await reaches('at_gate')
      await call('POST', `runs/${id}/answer`, answer)
    }
    await reaches('completed')
  }
  await stage('plan', '1-plan', times[0])
  await stage('stop', '2-ask', times[1], { answer: 'stop' })
  await stage('build', '3-build', times[2], { answer: 'build', note: 'Keep "min", not "minutes".' })
  await stage('review', '4-review', tasks[PLURALS], { answer: 'build' })
  await stage('tell', '5-tell', tasks[BLANK], { answer: 'build' })
  await stage('merge', '6-merge', tasks[SEARCH], { answer: 'build' })
  age(database, tasks, runs)
  return { project, tasks, runs }
}
