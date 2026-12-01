// PROTOTYPE, throwaway (#212). Made-up Workflows and Runs, kept in memory. A reload resets them.
import { useSyncExternalStore } from 'react'

export type RunState = 'queued' | 'running' | 'gate' | 'completed' | 'failed' | 'cancelled'
export type StepState =
  | 'not_reached'
  | 'queued'
  | 'running'
  | 'waiting'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'skipped'
export type StepType = 'agent' | 'condition' | 'issue' | 'notify' | 'gate'

export type LogLine = { kind: 'say' | 'tool' | 'denied' | 'error'; text: string }
export type RefChange = { ref: string; before: string | null; after: string | null }
export type Attempt = {
  n: number
  state: StepState
  started: string
  minutes: number
  usd: number
  limits: { minutes: number; usd: number }
  reason?: string
  log: LogLine[]
  output?: Record<string, string>
  refs?: RefChange[]
  accepted?: boolean
}
export type Step = {
  id: string
  type: StepType
  state: StepState
  /** One line on what it does or did. */
  summary: string
  /** What it was given, with references filled in. */
  input?: string
  output?: Record<string, string>
  note?: string
  attempts?: Attempt[]
  branches?: { label: string; taken: boolean | null; steps: Step[] }[]
  gate?: { message: string; answers: string[]; answer?: string; note?: string }
}
export type Run = {
  id: number
  taskId: number
  projectId: number
  taskTitle: string
  workflow: string
  state: RunState
  /** When it was Dispatched, and when it entered its present state. */
  dispatched: string
  since: string
  reason?: string
  issueChanged?: string
  branch?: string
  steps: Step[]
}
export type Workflow = {
  file: string
  name: string
  description: string
  projects: number[]
  needsIssue: boolean
  changesFiles: boolean
  error?: string
  outline: string[]
}

export const WORKFLOWS: Workflow[] = [
  {
    file: 'triage-and-implement.yaml',
    name: 'triage and implement',
    description: 'Triage the Issue, then ask for more information or implement it.',
    projects: [1, 2],
    needsIssue: true,
    changesFiles: true,
    outline: [
      'triage · Agent (read only)',
      'route · Condition on triage.outcome',
      '  needs_info → comment, relabel, notify',
      '  ready_for_agent → Gate, comment, implement, notify',
      '  otherwise → notify',
    ],
  },
  {
    file: 'second-opinion.yaml',
    name: 'second opinion',
    description: 'Read the code and say how you would approach this Task. Changes nothing.',
    projects: [1, 2, 3],
    needsIssue: false,
    changesFiles: false,
    outline: ['assess · Agent (read only)', 'tell · Notify'],
  },
  {
    file: 'release-notes.yaml',
    name: 'release-notes.yaml',
    description: '',
    projects: [1],
    needsIssue: false,
    changesFiles: false,
    error: 'steps[2].type: unknown Step type "shell"',
    outline: [],
  },
]

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

const BRIEF = `## Agent brief

A failed Sync is only visible on the Project's edit screen. Show it beside the Project switcher.

- Show when the last Sync succeeded and why the latest one failed.
- Clear it once a later Sync succeeds.
- Cover both layouts.`

const TRIAGE_LOG: LogLine[] = [
  { kind: 'say', text: 'Reading the Issue and the code around Sync.' },
  { kind: 'tool', text: 'Grep "sync_status" frontend/src' },
  { kind: 'tool', text: 'Read frontend/src/tasks/SyncNow.tsx' },
  { kind: 'denied', text: 'Bash: gh issue view 181 (no GitHub access)' },
  { kind: 'say', text: 'The Issue text I was given is enough. The work is clear and small.' },
]
const IMPLEMENT_LOG: LogLine[] = [
  { kind: 'say', text: 'Starting with a failing test for the banner.' },
  { kind: 'tool', text: 'Read frontend/src/App.tsx' },
  { kind: 'tool', text: 'Write frontend/src/tasks/syncError.test.ts' },
  { kind: 'tool', text: 'Bash: npm test' },
  { kind: 'say', text: '1 test fails as expected. Adding the component.' },
  { kind: 'tool', text: 'Edit frontend/src/tasks/SyncNow.tsx' },
  { kind: 'denied', text: 'WebFetch https://developer.mozilla.org/… (web not granted)' },
  { kind: 'tool', text: 'Bash: npm run lint && npm test' },
]

type Progress = 'triaging' | 'gate' | 'implementing' | 'needs_info' | 'implemented'

/** The reference pipeline's Steps, as far along as `progress` says. */
function reference(progress: Progress): Step[] {
  const triaged = progress !== 'triaging'
  const info = progress === 'needs_info'
  const asked = progress === 'gate'
  const going = progress === 'implementing' || progress === 'implemented'
  const done = progress === 'implemented'
  const outcome = info ? 'needs_info' : 'ready_for_agent'
  const state = (reached: boolean, skipped = false): StepState =>
    skipped ? 'skipped' : reached ? 'succeeded' : 'not_reached'

  const triage: Step = {
    id: 'triage',
    type: 'agent',
    state: triaged ? 'succeeded' : 'running',
    summary: triaged ? `outcome: ${outcome}` : 'Triage the Issue',
    input:
      'skill: mattpocock-skills:triage\n\nTriage the Issue below. Nobody can answer you during this run.\nChange nothing on GitHub: return what you would have written.\n\n#181 Show Sync errors beside the Project switcher\n…the Issue text as approved…',
    output: triaged
      ? {
          outcome,
          category: 'enhancement',
          comment: info ? 'Which errors should show: only auth failures, or any?' : BRIEF,
        }
      : undefined,
    attempts: [
      {
        n: 1,
        state: triaged ? 'succeeded' : 'running',
        started: ago(triaged ? 19 : 2),
        minutes: triaged ? 4 : 2,
        usd: triaged ? 0.41 : 0.12,
        limits: { minutes: 30, usd: 5 },
        log: triaged ? TRIAGE_LOG : TRIAGE_LOG.slice(0, 3),
      },
    ],
  }
  const label = (id: string, taken: boolean | null): Step => ({
    id,
    type: 'issue',
    state: state(taken === true, taken === false),
    summary: 'add enhancement',
    input: 'add: [enhancement]',
  })
  const category = (id: string, taken: boolean | null): Step => ({
    id,
    type: 'condition',
    state: state(taken === true, taken === false),
    summary: taken ? 'triage.category = enhancement' : 'on triage.category',
    branches: [
      {
        label: 'bug',
        taken: taken === null ? null : false,
        steps: [{ ...label(`${id}-bug`, false), summary: 'add bug', input: 'add: [bug]' }],
      },
      { label: 'enhancement', taken, steps: [label(`${id}-enhancement`, taken)] },
      { label: 'otherwise', taken: taken === null ? null : false, steps: [] },
    ],
  })
  const infoTaken = triaged ? info : null
  const readyTaken = triaged ? !info : null
  return [
    triage,
    {
      id: 'route',
      type: 'condition',
      state: state(triaged),
      summary: triaged ? `triage.outcome = ${outcome}` : 'on triage.outcome',
      branches: [
        {
          label: 'needs_info',
          taken: infoTaken,
          steps: [
            category('category-info', infoTaken),
            {
              id: 'ask',
              type: 'issue',
              state: state(info, infoTaken === false),
              summary: 'comment, add needs-info, remove needs-triage',
              input: 'comment: Which errors should show: only auth failures, or any?',
              output: info ? { comment: 'posted', labels: '+needs-info −needs-triage' } : undefined,
            },
            {
              id: 'tell-questions',
              type: 'notify',
              state: state(info, infoTaken === false),
              summary: 'triage has questions',
            },
          ],
        },
        {
          label: 'ready_for_agent',
          taken: readyTaken,
          steps: [
            category('category-ready', going || asked ? true : readyTaken),
            {
              id: 'check-brief',
              type: 'gate',
              state: asked ? 'waiting' : state(going, readyTaken === false),
              summary: going ? 'You answered “go”' : 'Post this brief and implement it?',
              gate: {
                message: `Post this brief and implement it?\n\n${BRIEF}`,
                answers: ['go', 'no'],
                answer: going ? 'go' : undefined,
                note: going ? 'Keep it to one component.' : undefined,
              },
            },
            {
              id: 'approve-brief',
              type: 'issue',
              state: state(going, readyTaken === false),
              summary: 'comment, add ready-for-agent, remove needs-triage',
              input: `comment: ${BRIEF}`,
              output: going
                ? { comment: 'posted', labels: '+ready-for-agent −needs-triage' }
                : undefined,
            },
            {
              id: 'implement',
              type: 'agent',
              state: done
                ? 'succeeded'
                : progress === 'implementing'
                  ? 'running'
                  : state(false, readyTaken === false),
              summary: done ? 'outcome: done' : 'Implement the Issue',
              input: `skill: mattpocock-skills:implement\n\nImplement the Issue below, following the agent brief.\n\n…the Issue text as approved…\n\n## Agent brief\n${BRIEF}`,
              output: done
                ? { outcome: 'done', summary: 'Banner added with 2 tests. Committed 9f2c1ab.' }
                : undefined,
              attempts: going
                ? [
                    {
                      n: 1,
                      state: done ? 'succeeded' : 'running',
                      started: ago(14),
                      minutes: 14,
                      usd: 2.31,
                      limits: { minutes: 60, usd: 10 },
                      log: IMPLEMENT_LOG,
                    },
                  ]
                : undefined,
            },
            {
              id: 'report',
              type: 'notify',
              state: state(done, readyTaken === false),
              summary: 'implement outcome and summary',
            },
          ],
        },
        {
          label: 'otherwise',
          taken: triaged ? false : null,
          steps: [
            {
              id: 'your-call',
              type: 'notify',
              state: state(false, triaged),
              summary: 'triage says …, your call',
            },
          ],
        },
      ],
    },
  ]
}

export function walk(steps: Step[], visit: (step: Step) => void) {
  for (const step of steps) {
    visit(step)
    step.branches?.forEach((branch) => walk(branch.steps, visit))
  }
}
export function allSteps(run: Run): Step[] {
  const list: Step[] = []
  walk(run.steps, (step) => list.push(step))
  return list
}
/** The Step the Run is at, or ended at. */
export function currentStep(run: Run): Step | undefined {
  const steps = allSteps(run)
  return (
    steps.find((s) => ['running', 'waiting', 'queued', 'failed', 'cancelled'].includes(s.state)) ??
    steps.filter((s) => s.state === 'succeeded').at(-1)
  )
}

function failImplement(
  steps: Step[],
  change: Partial<Attempt> & { reason: string },
): Step[] {
  walk(steps, (step) => {
    if (step.id !== 'implement') return
    step.state = 'failed'
    step.summary = change.reason
    step.attempts = [{ ...step.attempts![0], state: 'failed', ...change }]
  })
  return steps
}

function make(
  id: number,
  taskId: number,
  taskTitle: string,
  state: RunState,
  minutes: number,
  steps: Step[],
  extra: Partial<Run> = {},
): Run {
  return {
    id,
    taskId,
    projectId: 1,
    taskTitle,
    workflow: 'triage and implement',
    state,
    dispatched: ago(minutes + 20),
    since: ago(minutes),
    branch: `cdeck/${taskId}`,
    steps,
    ...extra,
  }
}

function initialRuns(): Run[] {
  const queued = reference('triaging')
  queued[0] = { ...queued[0], state: 'queued', attempts: undefined, summary: 'Waiting' }

  const limit = failImplement(reference('implementing'), {
    reason: 'Spend limit reached ($10.00)',
    usd: 10.08,
    minutes: 38,
    log: [...IMPLEMENT_LOG, { kind: 'error', text: 'error_max_budget_usd' }],
  })
  const refs = failImplement(reference('implementing'), {
    reason: 'Branches or tags other than the Task’s changed',
    minutes: 22,
    usd: 3.7,
    output: { outcome: 'done', summary: 'Worktree removal now waits for the step to end.' },
    refs: [
      { ref: 'refs/heads/main', before: '93137d5', after: 'a41be07' },
      { ref: 'refs/tags/v0.9', before: null, after: 'a41be07' },
    ],
  })
  const cancelled = reference('triaging')
  cancelled[0] = {
    ...cancelled[0],
    state: 'cancelled',
    summary: 'Cancelled by you',
    attempts: [{ ...cancelled[0].attempts![0], state: 'cancelled', reason: 'Cancelled by you' }],
  }

  return [
    make(1, 9004, 'Show Sync errors beside the Project switcher', 'gate', 12, reference('gate'), {
      issueChanged: '1 new Comment by octocat since Dispatch (Sync 3 min ago).',
    }),
    make(2, 9011, 'Run the linters before each commit', 'running', 14, reference('implementing')),
    make(3, 9003, 'Stop only the Sessions the user confirmed stopping', 'queued', 6, queued, {
      reason: 'Waiting: this Task has a Session open.',
    }),
    make(4, 9006, 'Per-Project board filters', 'failed', 45, limit, {
      reason: 'implement: Spend limit reached ($10.00)',
    }),
    make(5, 9012, 'Worktree removal races a running step', 'failed', 90, refs, {
      reason: 'implement: Branches or tags other than the Task’s changed',
    }),
    make(6, 9007, 'Try a second Agent behind the adapter', 'completed', 200, reference('needs_info')),
    make(7, 9007, 'Try a second Agent behind the adapter', 'cancelled', 3000, cancelled, {
      reason: 'Cancelled by you',
    }),
  ]
}

type Open = { taskId: number; runId: number; stepId?: string } | null
type State = {
  runs: Run[]
  /** The Run the variant shows in its own view. */
  open: Open
  /** Set to have the board open a Task's panel. */
  panelRequest: { projectId: number; taskId: number } | null
}

let state: State = { runs: initialRuns(), open: null, panelRequest: null }
const listeners = new Set<() => void>()
function set(change: Partial<State>) {
  state = { ...state, ...change }
  listeners.forEach((listener) => listener())
}
export function useStore() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => state,
  )
}

/** A Task's Runs, latest first. */
export const taskRuns = (runs: Run[], taskId: number) =>
  runs.filter((r) => r.taskId === taskId).sort((a, b) => b.dispatched.localeCompare(a.dispatched))
export const unfinished = (run: Run) => ['queued', 'running', 'gate'].includes(run.state)
export const needsYou = (run: Run) => run.state === 'gate' || run.state === 'failed'

export const openRun = (run: Run, stepId?: string) =>
  set({ open: { taskId: run.taskId, runId: run.id, stepId } })
export const closeRun = () => set({ open: null })
export const requestPanel = (projectId: number, taskId: number) =>
  set({ panelRequest: { projectId, taskId } })
export const clearPanelRequest = () => set({ panelRequest: null })

function change(runId: number, edit: (run: Run) => void) {
  set({
    runs: state.runs.map((run) => {
      if (run.id !== runId) return run
      const copy = structuredClone(run)
      edit(copy)
      copy.since = new Date().toISOString()
      return copy
    }),
  })
}

/** Why a Workflow can't be Dispatched on a Task, or null if it can. */
export function refusal(
  workflow: Workflow,
  task: { column: string; issue_number: number | null },
  parallel: boolean,
): string | null {
  if (workflow.error) return `Invalid file: ${workflow.error}`
  if (task.column === 'done') return 'No Run begins on a Task in Done.'
  if (workflow.needsIssue && task.issue_number === null) return 'Needs a Linked Task.'
  if (workflow.changesFiles && !parallel) return 'Needs Parallel Sessions on for this Project.'
  return null
}

export function dispatch(
  workflow: Workflow,
  task: { id: number; project_id: number; title: string },
): Run {
  const steps: Step[] =
    workflow.name === 'triage and implement'
      ? reference('triaging')
      : [
          {
            id: 'assess',
            type: 'agent',
            state: 'running',
            summary: 'Assess the Task',
            input: task.title,
            attempts: [
              {
                n: 1,
                state: 'running',
                started: new Date().toISOString(),
                minutes: 0,
                usd: 0,
                limits: { minutes: 30, usd: 5 },
                log: [{ kind: 'say', text: 'Reading the code.' }],
              },
            ],
          },
          { id: 'tell', type: 'notify', state: 'not_reached', summary: 'send the assessment' },
        ]
  const run = make(
    Math.max(...state.runs.map((r) => r.id)) + 1,
    task.id,
    task.title,
    'running',
    0,
    steps,
    { projectId: task.project_id, workflow: workflow.name, dispatched: new Date().toISOString() },
  )
  set({ runs: [...state.runs, run] })
  return run
}

export function answerGate(runId: number, answer: string, note: string) {
  change(runId, (run) => {
    const steps = reference(answer === 'go' ? 'implementing' : 'gate')
    walk(steps, (step) => {
      if (step.id === 'check-brief') {
        step.state = 'succeeded'
        step.summary = `You answered “${answer}”`
        step.gate = { ...step.gate!, answer, note }
      }
      if (answer !== 'go' && ['approve-brief', 'implement', 'report'].includes(step.id)) {
        step.state = 'skipped'
      }
    })
    run.steps = steps
    run.state = answer === 'go' ? 'running' : 'completed'
    run.issueChanged = undefined
  })
}

export function cancelRun(runId: number) {
  change(runId, (run) => {
    walk(run.steps, (step) => {
      if (!['running', 'waiting', 'queued'].includes(step.state)) return
      step.state = 'cancelled'
      step.summary = 'Cancelled by you'
      const last = step.attempts?.at(-1)
      if (last) Object.assign(last, { state: 'cancelled', reason: 'Cancelled by you' })
    })
    run.state = 'cancelled'
    run.reason = 'Cancelled by you'
  })
}

export function retryRun(runId: number, limits?: { minutes: number; usd: number }) {
  change(runId, (run) => {
    walk(run.steps, (step) => {
      if (step.state !== 'failed' && step.state !== 'cancelled') return
      step.state = step.type === 'gate' ? 'waiting' : 'running'
      step.summary = 'Retrying'
      if (step.type !== 'agent') return
      step.attempts = [
        ...(step.attempts ?? []),
        {
          n: (step.attempts?.length ?? 0) + 1,
          state: 'running',
          started: new Date().toISOString(),
          minutes: 0,
          usd: 0,
          limits: limits ?? { minutes: 30, usd: 5 },
          log: [{ kind: 'say', text: 'New conversation. Reading what is already in the Worktree.' }],
        },
      ]
    })
    run.state = 'running'
    run.reason = undefined
  })
}

export function acceptRefs(runId: number) {
  change(runId, (run) => {
    walk(run.steps, (step) => {
      if (step.state === 'failed') {
        const last = step.attempts!.at(-1)!
        Object.assign(last, { state: 'succeeded', accepted: true })
        step.state = 'succeeded'
        step.summary = 'outcome: done (changes accepted)'
        step.output = last.output
      }
      if (step.id === 'report') step.state = 'succeeded'
    })
    run.state = 'completed'
    run.reason = undefined
  })
}
