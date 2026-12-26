// Records real Sessions of Claude Code, and a real Run, for the sample `sessions` (run by record.sh,
// inside scripts/preview.sh). A Session is recorded as what its screen showed, several times a second,
// with what cdeck was told of it: its state, context use and the Tasks it finished.
import { execFileSync } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

import { setUp, until } from './seed.mjs'
import * as sample from './samples/sessions.mjs'

const root = process.env.MEDIA_ROOT
const url = process.env.URL
const data = process.env.XDG_DATA_HOME
const out = process.env.RECORD_TO
const DESKTOP = [130, 38]
const PHONE = [43, 44]
const EVERY = 200 // milliseconds between two looks at a screen
const MOST_MINUTES = 15

const { COOK, UNITS, SORT, PRINT, STOCK_PARTS, SUGGEST } = sample
// `answers` is how many prompts are answered with Enter, which takes what is selected.
const SCENES = {
  'cook-times': { task: COOK, size: DESKTOP },
  permission: { task: UNITS, size: DESKTOP, answers: 1 },
  question: { task: SORT, size: PHONE, answers: 1 },
  'child-tasks': { task: PRINT, size: DESKTOP },
  'parallel-1': { task: STOCK_PARTS[0], size: DESKTOP },
  'parallel-2': { task: STOCK_PARTS[1], size: DESKTOP },
  'parallel-3': { task: STOCK_PARTS[2], size: DESKTOP },
}

// All an Agent may do in the throwaway repository. Anything else asks, and only a scene that is
// about that expects it.
const SETTINGS = {
  permissions: {
    allow: ['Edit(/**)', ...['python3 -m unittest', 'cdeck task', 'cdeck guide', 'git add', 'git commit', 'git status', 'git diff', 'git log'].map((c) => `Bash(${c}:*)`)],
    deny: ['WebFetch', 'WebSearch', 'Bash(git push:*)'],
  },
  disableClaudeAiConnectors: true,
  disableBundledSkills: true,
  autoMemoryEnabled: false,
  spinnerTipsEnabled: false,
}

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms))
const tmux = (...args) => execFileSync('tmux', args, { encoding: 'utf8' })
const save = (name, content) => writeFileSync(join(out, `${name}.json`), JSON.stringify(content))
const wanted = (process.env.SCENES || [...Object.keys(SCENES), 'run'].join(' ')).split(/\s+/)

const made = await setUp(
  { url, root, configHome: process.env.XDG_CONFIG_HOME },
  { files: { ...sample.files(), '.claude/settings.json': JSON.stringify(SETTINGS, null, 2), '.gitignore': '__pycache__/\n' } },
)
const { call, project, tasks, repository } = made
execFileSync('git', ['-C', repository, 'config', 'user.name', 'pantry-dev'])
execFileSync('git', ['-C', repository, 'config', 'user.email', 'dev@pantry.invalid'])
cpSync(new URL('./samples/workflows', import.meta.url).pathname, join(process.env.XDG_CONFIG_HOME, 'cdeck/workflows'), { recursive: true })
await sample.makeTasks(made.task)

// Its server stays between two Sessions.
mkdirSync(join(process.env.XDG_CONFIG_HOME, 'tmux'), { recursive: true })
writeFileSync(join(process.env.XDG_CONFIG_HOME, 'tmux/tmux.conf'), `set -g exit-empty off\nset -g status off\nset -g focus-events on\nset-hook -g after-new-session "pipe-pane -O 'cat >> ${out}/#{session_name}.raw'"\n`)

const start = (task) => call('POST', `tasks/${tasks[task]}/start`, { model: 'sonnet' })
const stop = (task) => call('POST', `tasks/${tasks[task]}/stop`)

// Before any Agent: `cdeck` in a Session must reach this cdeck and no other. The `claude` of now is
// a stand-in that only looks.
await start(COOK)
const reached = await until('the look at `cdeck`', () => existsSync(join(root, 'reached')) && readFileSync(join(root, 'reached'), 'utf8'))
await stop(COOK)
const [command, address, ...list] = reached.trim().split('\n')
console.log(`In a Session, cdeck is ${command}, at ${address}, with:\n  ${list.join('\n  ')}`)
if (!command.startsWith(data) || address !== url || !reached.includes(COOK) || !reached.includes(SUGGEST))
  throw new Error('A Session would reach another cdeck. No Agent was run.')
symlinkSync(process.env.RECORD_CLAUDE, join(root, 'bin/claude.real'))
renameSync(join(root, 'bin/claude.real'), join(root, 'bin/claude'))

const look = (target) => {
  const text = tmux('display-message', '-p', '-t', target,
    '#{cursor_x} #{cursor_y} #{cursor_flag} #{@cdeck_key} #{@cdeck_state} #{@cdeck_usage} #{pane_title}',
    ';', 'capture-pane', '-e', '-p', '-N', '-t', target)
  const [head, ...lines] = text.split('\n')
  const [x, y, shown, key, state, usage, ...title] = head.split(' ')
  return { cursor: shown === '1' ? [+x, +y] : null, key, state: state.split(':')[0], usage: usage && JSON.parse(usage), title: title.join(' '), lines: lines.slice(0, -1) }
}

async function record(name, { task, size, answers = 0 }) {
  const id = tasks[task]
  const target = `=task-${id}:`
  const events = []
  let begun = null
  let last = { lines: [] }
  const seen = {}
  const finished = new Set()
  const add = (at, ...event) => events.push([Math.round(at * 100) / 100, ...event])
  const reply = (key) => {
    try {
      return JSON.parse(readFileSync(join(data, 'cdeck/exchanges', `${key}.json`), 'utf8')).reply
    } catch {
      return ''
    }
  }
  const note = (kind, at, ...value) => {
    const text = JSON.stringify(value)
    if (seen[kind] === text) return
    seen[kind] = text
    add(at, kind, ...value)
  }
  let given = 0
  let prompted = null
  let ready = null
  const opened = Date.now()
  let checked = 0
  for (;;) {
    await sleep(EVERY)
    const now = look(target)
    if (begun === null) {
      // Claude Code asks once whether to trust the repository, which is the one made above. It stands
      // on No.
      const plain = now.lines.map((line) => line.replace(/\x1b\[[\d;]*m/g, ''))
      if (!now.state && plain.some((line) => /^\s*❯\s*Yes, I trust this/.test(line))) tmux('send-keys', '-t', target, 'Enter')
      else if (!now.state && plain.some((line) => /Yes, I trust this/.test(line))) tmux('send-keys', '-t', target, 'Down')
      if (now.state !== 'working') {
        if (Date.now() - opened > 60000) throw new Error(`${name} did not begin:\n${now.lines.join('\n')}`)
        continue
      }
      begun = Date.now()
    }
    const at = (Date.now() - begun) / 1000
    const rows = {}
    now.lines.forEach((line, row) => line !== last.lines[row] && (rows[row] = line))
    if (Object.keys(rows).length || JSON.stringify(now.cursor) !== JSON.stringify(last.cursor)) add(at, 'screen', rows, now.cursor)
    last = now
    note('title', at, now.title)
    if (now.usage?.context != null) note('usage', at, now.usage.context, now.usage.model)
    note('state', at, now.state, now.state === 'ready' ? reply(now.key) : '')
    if (Date.now() - checked > 1000) {
      checked = Date.now()
      for (const child of await call('GET', `projects/${project}/tasks`))
        if (child.parent_id === id && child.column === 'done' && !finished.has(child.number)) {
          finished.add(child.number)
          add(at, 'finish', `T-${child.number}`)
        }
    }
    if (now.state === 'needs_input') {
      prompted ??= at
      if (given < answers && at - prompted > 5) {
        given++
        tmux('send-keys', '-t', target, 'Enter')
        await sleep(400)
      } else if (at - prompted > 60) break // one more than the scene expects
    } else prompted = null
    if (now.state === 'ready') {
      ready ??= at
      if (at - ready > 4) break
    } else ready = null
    if (at > MOST_MINUTES * 60) break
  }
  save(name, { columns: size[0], rows: size[1], events })
  await stop(task)
  const handoff = await until(`the Handoff note of ${name}`, async () => {
    const { handoff_note } = await call('GET', `tasks/${id}`)
    return handoff_note && !handoff_note.is_excerpt && handoff_note.text
  }, 70).catch(() => null)
  save(name, { columns: size[0], rows: size[1], events, handoff })
  console.log(`${name}: ${events.at(-1)[0]} s, ends ${last.state}, finished ${[...finished].join(' ') || 'none'}`)
}

async function recordRun() {
  const { body } = await call('GET', `tasks/${tasks[SUGGEST]}`)
  const { id } = await call('POST', `tasks/${tasks[SUGGEST]}/runs`, { workflow_id: 'plan-build-check', approved: { title: SUGGEST, body } })
  const reaches = (...states) =>
    until(`the Run to be ${states}`, async () => {
      const { state } = await call('GET', `runs/${id}`)
      return states.includes(state) && state
    }, MOST_MINUTES * 60)
  if ((await reaches('at_gate', 'failed')) === 'at_gate') {
    await call('POST', `runs/${id}/answer`, { answer: 'build' })
    await reaches('completed', 'failed')
  }
  const run = await call('GET', `runs/${id}`)
  const branch = (await call('GET', `tasks/${tasks[SUGGEST]}`)).worktree_branch
  const git = (...args) => execFileSync('git', ['-C', repository, ...args], { encoding: 'utf8' })
  const changed = branch ? git('diff', '--name-only', `main...${branch}`).split('\n').filter(Boolean) : []
  save('run', { ...run, files: Object.fromEntries(changed.map((path) => [path, git('show', `${branch}:${path}`)])) })
  // Each Attempt's log, below `tmp` or wherever the throwaway is.
  rmSync(join(out, root.split('/')[1]), { recursive: true, force: true })
  execFileSync('find', [data, '-name', 'raw.jsonl', '-exec', 'cp', '--parents', '{}', out, ';'])
  console.log(`run: ${run.state}`)
}

let failed = false
const work = []
for (const [name, scene] of Object.entries(SCENES)) {
  if (!wanted.includes(name)) continue
  tmux('set-option', '-g', 'default-size', scene.size.join('x'))
  await start(scene.task)
  work.push(record(name, scene))
}
if (wanted.includes('run')) work.push(recordRun())
for (const result of await Promise.allSettled(work))
  if (result.status === 'rejected') {
    failed = true
    console.error(result.reason)
  }
process.exit(failed ? 1 : 0)
