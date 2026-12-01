// PROTOTYPE, throwaway (#212). Variant C, "Timeline": a Run reads as what happened, in order, in a
// drawer over the board. What it needs from you stays pinned at the bottom. Dispatch is on the Card.
import { useState } from 'react'
import { useProjects } from '../projects/api'
import { noDrag } from '../tasks/cardDrag'
import type { Task } from '../tasks/api'
import { Elapsed } from '../tasks/Elapsed'
import {
  AttemptLine,
  CancelButton,
  Conversation,
  EndedActions,
  Fields,
  GateForm,
  Log,
  ReviewNotice,
  RunMark,
  StepMark,
  TYPE_LABEL,
  useDispatchOptions,
} from './parts'
import {
  closeRun,
  currentStep,
  dispatch,
  needsYou,
  openRun,
  taskRuns,
  unfinished,
  useStore,
  type Run,
  type Step,
} from './store'

export function CardC({ task }: { task: Task }) {
  const run = taskRuns(useStore().runs, task.id)[0]
  const [menu, setMenu] = useState(false)
  const { options, busy } = useDispatchOptions(task)
  const showRun = run && (unfinished(run) || run.state === 'failed')
  return (
    <div {...noDrag} className="p-stack">
      {showRun && (
        <button type="button" className="p-banner" data-state={run.state} onClick={() => openRun(run)}>
          <RunMark run={run} />
          <small>
            {run.state === 'gate'
              ? 'Answer it →'
              : run.state === 'failed'
                ? 'See why →'
                : `${currentStep(run)?.id} →`}
          </small>
        </button>
      )}
      <div className="p-row">
        {!busy && task.column !== 'done' && (
          <button type="button" aria-expanded={menu} onClick={() => setMenu(!menu)}>
            ▷ Workflow
          </button>
        )}
        {run && !showRun && (
          <button type="button" className="p-quiet" onClick={() => openRun(run)}>
            Last Run: {run.state}
          </button>
        )}
      </div>
      {menu && !busy && (
        <div className="popover p-stack p-card-menu">
          {options.map(({ workflow, refused }) => (
            <button
              key={workflow.file}
              type="button"
              className="p-list-row"
              disabled={refused !== null}
              onClick={() => {
                if (!window.confirm(`Dispatch “${workflow.name}” on “${task.title}”?`)) return
                openRun(dispatch(workflow, task))
                setMenu(false)
              }}
            >
              <span>
                <strong>{workflow.name}</strong>
                <br />
                <small className="muted">{refused ?? workflow.description}</small>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export function HeaderC() {
  const { runs } = useStore()
  const [open, setOpen] = useState(false)
  const projects = useProjects().data
  const list = runs.filter((r) => needsYou(r) && taskRuns(runs, r.taskId)[0].id === r.id)
  if (list.length === 0) return null
  return (
    <div className="p-menu">
      <button type="button" className="p-attention" onClick={() => setOpen(!open)}>
        ◆ {list.length}
      </button>
      {open && (
        <section aria-label="Runs that need you" className="popover p-menu-list p-stack">
          <h3>Runs that need you</h3>
          {list.map((run) => (
            <button
              key={run.id}
              type="button"
              className="p-list-row"
              onClick={() => {
                openRun(run)
                setOpen(false)
              }}
            >
              <span>
                <strong>{run.taskTitle}</strong>
                <br />
                <small className="muted">
                  {projects?.find((p) => p.id === run.projectId)?.name} ·{' '}
                  {run.reason ?? 'Waiting for your answer'}
                </small>
              </span>
              <RunMark run={run} />
            </button>
          ))}
        </section>
      )}
    </div>
  )
}

export function OverlayC() {
  const { open, runs } = useStore()
  const run = runs.find((r) => r.id === open?.runId)
  if (!run) return null
  return <Drawer key={run.id} run={run} earlier={taskRuns(runs, run.taskId)} />
}

function Drawer({ run, earlier }: { run: Run; earlier: Run[] }) {
  const [whole, setWhole] = useState(false)
  const at = currentStep(run)
  const waiting =
    at && (at.state === 'waiting' || at.state === 'failed' || at.state === 'cancelled')
  return (
    <aside aria-label="Run" className="p-overlay p-drawer">
      <div className="view-bar p-row p-spread p-bar">
        <span className="p-title">
          <strong>{run.taskTitle}</strong>
          <br />
          <small>
            {run.workflow} · <RunMark run={run} />
          </small>
        </span>
        <CancelButton run={run} />
        <button type="button" onClick={closeRun}>
          Close
        </button>
      </div>
      <div className="p-feed">
        <div className="p-row p-spread">
          {earlier.length > 1 ? (
            <select
              aria-label="Run"
              value={run.id}
              onChange={(e) => openRun(earlier.find((r) => r.id === Number(e.target.value))!)}
            >
              {earlier.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.state} · {new Date(r.dispatched).toLocaleString()}
                </option>
              ))}
            </select>
          ) : (
            <span />
          )}
          <label>
            <input type="checkbox" checked={whole} onChange={(e) => setWhole(e.target.checked)} />{' '}
            Show the whole Workflow
          </label>
        </div>
        <p className="muted">
          Dispatched by you <Elapsed since={run.dispatched} /> ago
        </p>
        <Feed run={run} steps={run.steps} whole={whole} atId={at?.id} />
        {run.state === 'completed' && <p className="p-run-mark" data-state="completed">✓ Completed</p>}
        <ReviewNotice run={run} />
      </div>
      {waiting && (
        <footer className="p-dock" data-state={run.state}>
          <strong>
            {at.state === 'waiting' ? 'Your answer' : run.state === 'failed' ? run.reason : 'Cancelled'}
          </strong>
          {at.gate && <GateForm run={run} step={at} />}
          <EndedActions run={run} step={at} />
        </footer>
      )}
    </aside>
  )
}

/** The Steps that happened, in order, with each Condition's branch following it. */
function Feed({
  run,
  steps,
  whole,
  atId,
}: {
  run: Run
  steps: Step[]
  whole: boolean
  atId?: string
}) {
  return (
    <ol className="p-timeline">
      {steps
        .filter((s) => whole || !['skipped', 'not_reached'].includes(s.state))
        .map((step) => {
          const taken = step.branches?.find((b) => b.taken)
          const skipped = step.branches?.filter((b) => b.taken === false) ?? []
          return (
            <li key={step.id} data-state={step.state}>
              <Entry run={run} step={step} live={step.id === atId && step.state === 'running'} />
              {step.branches && taken && (
                <>
                  <p>
                    → took <strong>{taken.label}</strong>
                    {!whole && skipped.length > 0 && (
                      <small className="muted">
                        {' '}
                        · skipped {skipped.map((b) => b.label).join(', ')}
                      </small>
                    )}
                  </p>
                  <Feed run={run} steps={taken.steps} whole={whole} atId={atId} />
                </>
              )}
              {whole &&
                step.branches
                  ?.filter((b) => b !== taken)
                  .map((b) => (
                    <div key={b.label} className="p-branch" data-taken={String(b.taken)}>
                      <small className="muted">{b.label}</small>
                      <Feed run={run} steps={b.steps} whole={whole} atId={atId} />
                    </div>
                  ))}
            </li>
          )
        })}
    </ol>
  )
}

function Entry({ run, step, live }: { run: Run; step: Step; live: boolean }) {
  const attempt = step.attempts?.at(-1)
  return (
    <div className="p-stack">
      <div>
        <StepMark state={step.state} /> <strong>{step.id}</strong>{' '}
        <small className="muted">{TYPE_LABEL[step.type]}</small>
        <br />
        {step.summary}
      </div>
      {step.state !== 'waiting' && step.gate && <GateForm run={run} step={step} />}
      {step.output && <Fields values={step.output} />}
      {step.attempts
        ?.slice()
        .reverse()
        .map((a) => (
          <details key={a.n} open={live && a === attempt}>
            <summary>
              <AttemptLine attempt={a} />
            </summary>
            <Log attempt={a} />
          </details>
        ))}
      {step.input && (
        <details>
          <summary>Input</summary>
          <pre className="p-plain">{step.input}</pre>
        </details>
      )}
      <Conversation run={run} step={step} />
    </div>
  )
}
