// Pantry with a GitHub repo and Tasks waiting in Intake: Issues that Sync brought in, through a
// stand-in `gh` with an invented repository, and one Task an Agent made. Nothing is run.
import { chmodSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

import { age, setUp, until } from '../seed.mjs'

const ISSUES = {
  41: {
    title: 'The shopping list loses ticks when the phone sleeps',
    author: 'sample-shopper',
    body: 'Tick a few items in the shop and lock the phone. When you open it again, some are unticked.\n\nIt happens most with a weak signal.',
  },
  42: { title: 'Let me print a recipe', author: 'sample-cook', body: 'One page, without the buttons.' },
}

export const ISSUE = ISSUES[41].title

// Answers only what a Sync and an opened Task ask.
const GH = `#!/usr/bin/env node
const ISSUES = ${JSON.stringify(ISSUES)}
const args = process.argv.slice(2)
if (!args.includes('graphql')) {
  console.log('[]')
  process.exit()
}
const query = args.find((a) => a.startsWith('query=')) ?? ''
const node = ([number, { title, body, author }]) => ({
  number: Number(number), title, body, author: { login: author },
  url: 'https://github.com/example/pantry/issues/' + number,
  labels: { totalCount: 0, nodes: [] },
})
const repository = { hasIssuesEnabled: true }
const errors = []
if (/issue\\(number: \\d+\\) \\{\\s*comments/.test(query))
  repository.issue = { comments: { totalCount: 0, pageInfo: { hasNextPage: false }, nodes: [] } }
else if (query.includes('issues(states: OPEN'))
  repository.issues = { pageInfo: { hasNextPage: false }, nodes: Object.entries(ISSUES).map(node) }
else
  // \`issue\` is the alias of an opened Task's read of its one Issue; a Sync's are \`i41\` and so on.
  for (const [, alias, number] of query.matchAll(/(issue|i\\d+): issue\\(number: (\\d+)\\)/g)) {
    if (query.includes('parent {')) repository[alias] = { parent: null, blockedBy: { totalCount: 0, nodes: [] } }
    else repository[alias] = ISSUES[number] ? { ...node([number, ISSUES[number]]), state: 'OPEN' } : null
    if (!repository[alias])
      errors.push({ type: 'NOT_FOUND', path: ['repository', alias], message: 'Not found' })
  }
console.log(JSON.stringify({ data: { repository }, errors }))
process.exit(errors.length ? 1 : 0)
`

export async function seed({ url, root, configHome, database }) {
  writeFileSync(join(root, 'bin/gh'), GH)
  chmodSync(join(root, 'bin/gh'), 0o755)
  const { call, project, tasks, task } = await setUp({ url, root, configHome }, {})
  await task('Scale a recipe to any number of servings', 'now', {})
  await task('Sync ticked items between phones', 'next', {})
  await task('Sort the shopping list by aisle', 'next', {})
  await task('Scan a barcode to add an item', 'later', {})

  await call('PATCH', `projects/${project}`, { github_repo: 'example/pantry' })
  await call('POST', `projects/${project}/sync`)
  const linked = await until('the Issues to arrive', async () => {
    const found = (await call('GET', `projects/${project}/tasks`)).filter((t) => t.issue_number)
    return found.length === Object.keys(ISSUES).length && found
  })
  for (const { id, title } of linked) tasks[title] = id

  // As `cdeck task create` in a Session does.
  const made = await fetch(`${url}/api/projects/${project}/tasks`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Cdeck-Author': 'agent' },
    body: JSON.stringify({ title: 'Warn when the yeast is out of date' }),
    signal: AbortSignal.timeout(20000),
  })
  if (!made.ok) throw new Error(`An Agent's Task: ${made.status} ${await made.text()}`)
  tasks['Warn when the yeast is out of date'] = (await made.json()).id

  age(database, tasks, {})
  return { project, tasks }
}
