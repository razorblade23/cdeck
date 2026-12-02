import { useState } from 'react'
import { useBackToClose } from '../navigation'
import { useNarrowScreen } from '../layout'
import { LAYERS } from '../layers'
import {
  useAccept,
  useAnswer,
  useAttemptLog,
  useIssueChange,
  useRetry,
  useRun,
  useSheet,
  useTaskRuns,
  type Run,
  type RunAttempt,
  type RunStep,
} from './api'
import { closeRunDrawer, openRunDrawer, useOpenRunId } from './overlays'
import { ApprovedText } from './DispatchSheet'
import {
  acceptOffer,
  attemptFigures,
  describeEvent,
  reviewNotice,
  answerToSend,
  failureDock,
  gateDock,
  limitsToSend,
  runStateLabel,
  type LimitFields,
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
  const notice = reviewNotice(run)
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
        <button type="button" onClick={closeRunDrawer}>
          Close
        </button>
      </header>
      <div className="run-body run-stack">
        {notice && (
          <p className="run-warning" role="note">
            {notice}
          </p>
        )}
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
          {run.steps.map((step) => (
            <StepEntry key={step.id} runId={run.id} step={step} />
          ))}
        </ol>
        {run.steps.length === 0 && <p className="muted">Nothing has begun yet.</p>}
      </div>
      <FailureDock run={run} />
      <GateDock run={run} />
    </>
  )
}

/**
 * Pinned at the bottom of a Failed Run: the reason, and **Retry from** the Step that failed, with
 * its limits to raise. Retrying is an Approval, so for a Linked Task it shows the Issue text as it
 * is now and sends it back, as Dispatch does. Nothing is retried but by this button.
 */
function FailureDock({ run }: { run: Run }) {
  const dock = failureDock(run)
  return dock ? <FailureDockBody run={run} dock={dock} /> : null
}

function FailureDockBody({ run, dock }: { run: Run; dock: NonNullable<ReturnType<typeof failureDock>> }) {
  const retry = useRetry(run.id)
  const [edited, setEdited] = useState<Partial<LimitFields>>({})
  const [problem, setProblem] = useState<string | null>(null)
  const linked = run.issue_number !== null
  const sheet = useSheet(run.task_id, run.workflow_id)
  const fields = { ...dock.fields, ...edited }
  const last = run.steps.find((s) => s.key === dock.stepKey)?.attempts.at(-1)?.limits ?? {}
  const waiting = linked && !sheet.data

  function submit() {
    const sending = limitsToSend(fields, last)
    if (sending.error !== undefined) return setProblem(sending.error)
    setProblem(null)
    retry.mutate({ limits: sending.limits, approved: sheet.data?.approved ?? null })
  }

  return (
    <footer className="run-dock" aria-label="Failed">
      <p className="run-failure" role="alert">
        <strong>Failed at {dock.stepKey}.</strong> {dock.reason}
      </p>
      {linked && (
        <details>
          <summary>Text you approve by retrying</summary>
          {sheet.isPending && <p>Reading…</p>}
          {sheet.error && <p role="alert">{sheet.error.message}</p>}
          {sheet.data && <ApprovedText approved={sheet.data.approved} />}
        </details>
      )}
      <form
        className="run-row"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        {dock.fields.minutes + dock.fields.usd + dock.fields.turns !== '' &&
          (['minutes', 'usd', 'turns'] as const).map((name) => (
            <label key={name} className="run-limit">
              {name}
              <input
                inputMode="decimal"
                value={fields[name]}
                placeholder={name === 'turns' ? 'no limit' : ''}
                onChange={(e) => setEdited({ ...edited, [name]: e.target.value })}
              />
            </label>
          ))}
        <button type="submit" data-variant="primary" disabled={waiting || retry.isPending}>
          Retry from {dock.stepKey}
        </button>
      </form>
      {problem && <p role="alert">{problem}</p>}
      {retry.error && <p role="alert">{retry.error.message}</p>}
      <AcceptOffer run={run} waiting={waiting} />
    </footer>
  )
}

/**
 * Offered only where a Step failed solely because branches or tags changed: each ref's old and
 * new value, and **Accept**, which counts the Step as succeeded and carries the Run on. Nothing is
 * restored, and Accepting is an Approval, so for a Linked Task it sends the Issue text shown above.
 */
function AcceptOffer({ run, waiting }: { run: Run; waiting: boolean }) {
  const offer = acceptOffer(run)
  const accept = useAccept(run.id)
  const sheet = useSheet(run.task_id, run.workflow_id)
  if (!offer) return null
  return (
    <section aria-label="Accept">
      <p className="run-warning" role="status">
        These branches or tags changed while {offer.stepKey} ran. cdeck restores nothing.
      </p>
      <ul className="run-plain">
        {offer.changes.map((change) => (
          <li key={change.ref}>
            <code>{change.ref}</code> {change.kind}: {change.old ?? 'did not exist'} →{' '}
            {change.new ?? 'deleted'}
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={waiting || accept.isPending}
        onClick={() => accept.mutate({ approved: sheet.data?.approved ?? null })}
      >
        Accept these changes and carry on
      </button>
      {accept.error && <p role="alert">{accept.error.message}</p>}
    </section>
  )
}

/**
 * Pinned at the bottom of a Run At a Gate: the message, the answers, an optional note and, if the
 * Issue changed since you approved it, a warning that does not stop you. Your Answer is final.
 */
function GateDock({ run }: { run: Run }) {
  const dock = gateDock(run)
  return dock ? <GateDockBody run={run} dock={dock} /> : null
}

function GateDockBody({ run, dock }: { run: Run; dock: NonNullable<ReturnType<typeof gateDock>> }) {
  const answer = useAnswer(run.id)
  const change = useIssueChange(run.id, run.issue_number !== null)
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState<string | null>(null)

  function submit(picked: string) {
    const sending = answerToSend(picked, note, dock.answers)
    if (sending.error !== undefined) return setProblem(sending.error)
    setProblem(null)
    answer.mutate({ answer: sending.answer, note: sending.note })
  }

  return (
    <footer className="run-dock" data-kind="gate" aria-label="At a Gate">
      <p className="run-gate-message">{dock.message}</p>
      {change.data?.changed && (
        <p className="run-warning" role="status">
          The Issue has changed since you approved it. You can still answer.
        </p>
      )}
      <label className="run-limit">
        Note (optional)
        <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="run-row">
        {dock.answers.map((text) => (
          <button key={text} type="button" disabled={answer.isPending} onClick={() => submit(text)}>
            {text}
          </button>
        ))}
      </div>
      <p className="muted">Your Answer is final.</p>
      {problem && <p role="alert">{problem}</p>}
      {answer.error && <p role="alert">{answer.error.message}</p>}
    </footer>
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
