// PROTOTYPE, throwaway (#212). The small pieces every variant needs. Layout is each variant's own.
import { useState } from 'react'
import { useProjects } from '../projects/api'
import type { Task } from '../tasks/api'
import { Elapsed } from '../tasks/Elapsed'
import {
  acceptRefs,
  answerGate,
  cancelRun,
  refusal,
  retryRun,
  taskRuns,
  unfinished,
  useStore,
  WORKFLOWS,
  type Attempt,
  type Run,
  type RunState,
  type Step,
  type StepState,
  type Workflow,
} from './store'

export const RUN_LABEL: Record<RunState, string> = {
  queued: 'Queued',
  running: 'Running',
  gate: 'At a Gate',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
}
export const STEP_LABEL: Record<StepState, string> = {
  not_reached: 'Not reached',
  queued: 'Queued',
  running: 'Running',
  waiting: 'Waiting',
  succeeded: 'Succeeded',
  failed: 'Failed',
  cancelled: 'Cancelled',
  skipped: 'Skipped',
}
export const ICON: Record<StepState | 'gate' | 'completed', string> = {
  not_reached: '○',
  queued: '◔',
  running: '◐',
  waiting: '◆',
  gate: '◆',
  succeeded: '✓',
  completed: '✓',
  failed: '✕',
  cancelled: '⊘',
  skipped: '–',
}
export const TYPE_LABEL = {
  agent: 'Agent',
  condition: 'Condition',
  issue: 'Issue',
  notify: 'Notify',
  gate: 'Gate',
}

export function StepMark({ state }: { state: StepState }) {
  return (
    <span className="p-mark" data-state={state} title={STEP_LABEL[state]}>
      {ICON[state]}
    </span>
  )
}

export function RunMark({ run, since = true }: { run: Run; since?: boolean }) {
  return (
    <strong className="p-run-mark" data-state={run.state}>
      {ICON[run.state]} {RUN_LABEL[run.state]}
      {since && (
        <>
          {' · '}
          <Elapsed since={run.since} />
        </>
      )}
    </strong>
  )
}

export function Fields({ values }: { values: Record<string, string> }) {
  return (
    <dl className="p-fields">
      {Object.entries(values).map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Log({ attempt }: { attempt: Attempt }) {
  const [deniedOnly, setDeniedOnly] = useState(false)
  const denied = attempt.log.filter((l) => l.kind === 'denied').length
  return (
    <div>
      {denied > 0 && (
        <button type="button" aria-pressed={deniedOnly} onClick={() => setDeniedOnly(!deniedOnly)}>
          {denied} denied tool call{denied > 1 ? 's' : ''}
        </button>
      )}
      <ol className="p-log">
        {attempt.log
          .filter((l) => !deniedOnly || l.kind === 'denied')
          .map((line, i) => (
            <li key={i} data-kind={line.kind}>
              {line.kind === 'denied' ? 'Denied · ' : ''}
              {line.text}
            </li>
          ))}
        {attempt.state === 'running' && <li data-kind="live">● live, read only</li>}
      </ol>
    </div>
  )
}

export function AttemptLine({ attempt }: { attempt: Attempt }) {
  return (
    <span className="muted">
      Attempt {attempt.n} · {STEP_LABEL[attempt.state]}
      {attempt.accepted && ' (accepted)'} · {attempt.minutes} of {attempt.limits.minutes} min · ≈$
      {attempt.usd.toFixed(2)} of ${attempt.limits.usd}
    </span>
  )
}

/** Resume of an Agent step's conversation, offered once the Run has ended. */
export function Conversation({ run, step }: { run: Run; step: Step }) {
  if (step.type !== 'agent' || !step.attempts) return null
  const ended = !unfinished(run)
  return (
    <div className="p-row">
      <button
        type="button"
        disabled={!ended}
        onClick={() =>
          window.confirm(
            'This conversation holds text that strangers may have written, and a Session runs with your usual permissions. Resume it?',
          )
        }
      >
        Resume conversation
      </button>
      {!ended && <span className="muted">once the Run has ended</span>}
    </div>
  )
}

export function GateForm({ run, step }: { run: Run; step: Step }) {
  const [picked, setPicked] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const gate = step.gate!
  if (step.state !== 'waiting') {
    return gate.answer ? (
      <Fields values={{ answer: gate.answer, note: gate.note || '(none)' }} />
    ) : null
  }
  return (
    <form
      className="p-gate"
      onSubmit={(e) => {
        e.preventDefault()
        if (picked) answerGate(run.id, picked, note)
      }}
    >
      {run.issueChanged && (
        <p className="p-warning">
          ⚠ The Issue differs from this Run’s copy: {run.issueChanged} To take it in, Cancel and
          Dispatch again.
        </p>
      )}
      <p className="p-plain">{gate.message}</p>
      <div className="p-row">
        {gate.answers.map((answer) => (
          <button
            key={answer}
            type="button"
            className="p-answer"
            aria-pressed={picked === answer}
            onClick={() => setPicked(answer)}
          >
            {answer}
          </button>
        ))}
      </div>
      <textarea
        aria-label="Note (optional)"
        placeholder="Note (optional)"
        rows={2}
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <button type="submit" data-variant="primary" disabled={!picked}>
        {picked ? `Answer “${picked}” (final)` : 'Pick an answer'}
      </button>
    </form>
  )
}

/** Retry and Accept, for a Failed or Cancelled Run that is its Task's latest. */
export function EndedActions({ run, step }: { run: Run; step: Step }) {
  const { runs } = useStore()
  const last = step.attempts?.at(-1)
  const [minutes, setMinutes] = useState(last?.limits.minutes ?? 30)
  const [usd, setUsd] = useState(last?.limits.usd ?? 5)
  if (run.state !== 'failed' && run.state !== 'cancelled') return null
  if (step.state !== 'failed' && step.state !== 'cancelled') return null
  if (taskRuns(runs, run.taskId)[0].id !== run.id) {
    return <p className="muted">Only the Task’s latest Run can be retried.</p>
  }
  return (
    <div className="p-actions">
      {last?.refs && (
        <fieldset>
          <legend>Changed outside the Task’s branch</legend>
          <table className="p-refs">
            <thead>
              <tr>
                <th>Ref</th>
                <th>Was</th>
                <th>Now</th>
              </tr>
            </thead>
            <tbody>
              {last.refs.map((r) => (
                <tr key={r.ref}>
                  <td>{r.ref}</td>
                  <td>{r.before ?? 'absent'}</td>
                  <td>{r.after ?? 'deleted'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">
            Some of these may be yours or another Task’s. cdeck restores nothing.
          </p>
          <button
            type="button"
            data-variant="primary"
            onClick={() =>
              window.confirm('Take these changes as they are and carry on?') && acceptRefs(run.id)
            }
          >
            Accept changes and carry on
          </button>
        </fieldset>
      )}
      <div className="p-row">
        {step.type === 'agent' && (
          <>
            <label>
              Minutes{' '}
              <input
                type="number"
                min={1}
                value={minutes}
                onChange={(e) => setMinutes(Number(e.target.value))}
              />
            </label>
            <label>
              Spend ${' '}
              <input
                type="number"
                min={1}
                value={usd}
                onChange={(e) => setUsd(Number(e.target.value))}
              />
            </label>
          </>
        )}
        <button
          type="button"
          data-variant={last?.refs ? undefined : 'primary'}
          onClick={() => retryRun(run.id, step.type === 'agent' ? { minutes, usd } : undefined)}
        >
          Retry from {step.id}
        </button>
      </div>
    </div>
  )
}

export function CancelButton({ run }: { run: Run }) {
  if (!unfinished(run)) return null
  return (
    <button
      type="button"
      data-variant="danger"
      onClick={() =>
        window.confirm(
          `Cancel this Run of “${run.workflow}”? A running step is stopped. Files, commits and GitHub writes stay.`,
        ) && cancelRun(run.id)
      }
    >
      Cancel Run
    </button>
  )
}

/** Shown where a Run ends, if it may have written code. */
export function ReviewNotice({ run }: { run: Run }) {
  const wrote = run.steps.length > 0 && JSON.stringify(run.steps).includes('"id":"implement"')
  if (unfinished(run) || !wrote || run.reason === 'Cancelled by you') return null
  const reached = run.steps.some((s) => JSON.stringify(s).includes('mattpocock-skills:implement'))
  if (!reached || run.branch === undefined || !hasImplementAttempt(run.steps)) return null
  return (
    <p className="p-warning">
      Review the code on <code>{run.branch}</code> like a stranger’s pull request.
    </p>
  )
}
function hasImplementAttempt(steps: Step[]): boolean {
  return steps.some(
    (s) =>
      (s.id === 'implement' && Boolean(s.attempts)) ||
      s.branches?.some((b) => hasImplementAttempt(b.steps)),
  )
}

/** The Workflows that name a Task's Project, each with why it can't be Dispatched, if it can't. */
export function useDispatchOptions(task: Task) {
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const { runs } = useStore()
  const busy = taskRuns(runs, task.id).find(unfinished)
  const options: { workflow: Workflow; refused: string | null }[] = WORKFLOWS.filter((w) =>
    w.projects.includes(task.project_id),
  ).map((workflow) => ({
    workflow,
    refused: refusal(workflow, task, project?.parallel_sessions ?? false),
  }))
  return { options, busy }
}
