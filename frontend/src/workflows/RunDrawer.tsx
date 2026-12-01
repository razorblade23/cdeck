import { useState } from 'react'
import { useBackToClose } from '../navigation'
import { useNarrowScreen } from '../layout'
import { LAYERS } from '../layers'
import {
  useAttemptLog,
  useCancelRun,
  useRun,
  useTaskRuns,
  type Run,
  type RunAttempt,
  type RunStep,
} from './api'
import { closeRunDrawer, openRunDrawer, useOpenRunId } from './overlays'
import {
  attemptFigures,
  cancelledNote,
  cancelQuestion,
  describeEvent,
  isUnfinished,
  reachedSteps,
  runStateLabel,
  stepsNotReached,
} from './runView'

/** The drawer of the Run that is open, if one is. */
export function RunDrawerHost() {
  const runId = useOpenRunId()
  if (runId === null) return null
  return <RunDrawer key={runId} runId={runId} />
}

/**
 * A Run, over the board, or the whole screen on a phone: its header, then its Steps in order,
 * each Agent step with a fold for every Attempt. What a Run needs of you is pinned below, by the
 * tickets that build those controls.
 */
function RunDrawer({ runId }: { runId: number }) {
  useBackToClose(closeRunDrawer)
  const narrow = useNarrowScreen()
  const run = useRun(runId)
  return (
    <aside
      aria-label="Run"
      className={narrow ? 'run-drawer fits-phone' : 'run-drawer'}
      style={{ zIndex: LAYERS.runDrawer }}
    >
      {run.isPending && <p className="run-pad">Reading…</p>}
      {run.error && (
        <div className="run-pad run-stack">
          <p role="alert">{run.error.message}</p>
          <button type="button" onClick={closeRunDrawer}>
            Close
          </button>
        </div>
      )}
      {run.data && <RunView run={run.data} />}
    </aside>
  )
}

function RunView({ run }: { run: Run }) {
  const earlier = useTaskRuns(run.task_id).data ?? []
  const cancel = useCancelRun(run.id)
  const [showUnreached, setShowUnreached] = useState(false)
  const reached = reachedSteps(run.steps)
  const unreached = stepsNotReached(run.steps, run.outline)
  const note = cancelledNote(run)
  return (
    <>
      <header className="run-bar">
        <div className="run-title">
          <strong>{run.task_title}</strong>
          <br />
          <small>
            {run.workflow_name} ·{' '}
            <span className="run-state" data-state={run.state}>
              {runStateLabel(run.state)}
            </span>
          </small>
        </div>
        {isUnfinished(run.state) && (
          <button
            type="button"
            disabled={cancel.isPending}
            onClick={() => {
              if (window.confirm(cancelQuestion(run))) cancel.mutate()
            }}
          >
            Cancel Run
          </button>
        )}
        <button type="button" onClick={closeRunDrawer}>
          Close
        </button>
      </header>
      <div className="run-body run-stack">
        {cancel.error && <p role="alert">{cancel.error.message}</p>}
        {note && <p className="muted">{note}</p>}
        {earlier.length > 1 && (
          <select
            aria-label="Earlier Runs"
            value={run.id}
            onChange={(e) => openRunDrawer(Number(e.target.value))}
          >
            {earlier.map((r) => (
              <option key={r.id} value={r.id}>
                {runStateLabel(r.state)} · {new Date(r.created_at + 'Z').toLocaleString()}
              </option>
            ))}
          </select>
        )}
        <ol className="run-timeline" aria-label="Steps">
          {reached.map((step) => (
            <StepEntry key={step.id} runId={run.id} step={step} />
          ))}
        </ol>
        {reached.length === 0 && <p className="muted">Nothing has begun yet.</p>}
        {unreached.length > 0 && (
          <label>
            <input
              type="checkbox"
              checked={showUnreached}
              onChange={(e) => setShowUnreached(e.target.checked)}
            />{' '}
            Show Steps not reached
          </label>
        )}
        {showUnreached && (
          <ol className="run-timeline muted" aria-label="Steps not reached">
            {unreached.map((row) => (
              <li key={row.key} data-state="not-reached">
                <strong>{row.key}</strong> <small>{row.type}</small>
                {row.detail && <small> · {row.detail}</small>}
              </li>
            ))}
          </ol>
        )}
      </div>
    </>
  )
}

function StepEntry({ runId, step }: { runId: number; step: RunStep }) {
  return (
    <li data-state={step.state}>
      <div>
        <strong>{step.key}</strong> <small className="muted">{step.type}</small>{' '}
        <span className="run-state" data-state={step.state}>
          {step.state}
        </span>
      </div>
      {step.type === 'condition' && step.branch && (
        <p className="muted">
          took <strong>{step.branch}</strong>
        </p>
      )}
      {step.failure_message &&<p className="run-failure">{step.failure_message}</p>}
      {step.output && (
        <details>
          <summary>Result</summary>
          <pre className="run-plain" aria-label="Result">
            {JSON.stringify(step.output, null, 2)}
          </pre>
        </details>
      )}
      {step.attempts.map((attempt) => (
        <AttemptFold key={attempt.id} runId={runId} attempt={attempt} />
      ))}
    </li>
  )
}

function AttemptFold({ runId, attempt }: { runId: number; attempt: RunAttempt }) {
  const [open, setOpen] = useState(attempt.state === 'running')
  const log = useAttemptLog(runId, attempt.id, open)
  const figures = attemptFigures(attempt)
  const lines = (log.data?.events ?? []).flatMap((event) => describeEvent(event) ?? [])
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        Attempt {attempt.number} · {attempt.state.replaceAll('_', ' ')} · {figures.time} ·{' '}
        {figures.spend}
      </summary>
      <p className="muted">
        {figures.turns}
        {attempt.reset && ` · the Plan limit resets ${attempt.reset}`}
      </p>
      {attempt.reason && <p className="muted">Ended by: {attempt.reason.replaceAll('_', ' ')}</p>}
      <ol className="run-log" aria-label="Log">
        {lines.map((line, index) => (
          <li key={index} data-kind={line.kind}>
            {line.text}
          </li>
        ))}
        {open && log.isSuccess && lines.length === 0 && <li className="muted">Nothing yet.</li>}
      </ol>
    </details>
  )
}
