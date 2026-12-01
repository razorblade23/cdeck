// PROTOTYPE, throwaway (#212). Variant B, "Run page": a Run has a screen of its own, an outline of
// Steps beside the chosen Step. In the phone layout these are two screens.
import { useState } from 'react'
import { useNarrowScreen } from '../layout'
import { useProjects } from '../projects/api'
import { useTask, type Task } from '../tasks/api'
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
  STEP_LABEL,
  StepMark,
  TYPE_LABEL,
  useDispatchOptions,
} from './parts'
import {
  allSteps,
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

export function CardB({ task }: { task: Task }) {
  const run = taskRuns(useStore().runs, task.id)[0]
  if (!run) return null
  return (
    <button type="button" className="p-pill" data-state={run.state} onClick={() => openRun(run)}>
      <RunMark run={run} since={unfinished(run)} />
      {run.state !== 'completed' && <span> · {currentStep(run)?.id}</span>}
    </button>
  )
}

export function PanelB({ task }: { task: Task }) {
  const list = taskRuns(useStore().runs, task.id)
  const [choosing, setChoosing] = useState(false)
  const { busy } = useDispatchOptions(task)
  return (
    <section aria-label="Runs" className="p-stack p-b-panel">
      <div className="p-row p-spread">
        <h3>Runs</h3>
        {!busy && task.column !== 'done' && (
          <button type="button" onClick={() => setChoosing(true)}>
            Run a Workflow…
          </button>
        )}
      </div>
      {list.length === 0 && <p className="muted">No Runs yet.</p>}
      {list.map((run) => (
        <button key={run.id} type="button" className="p-list-row" onClick={() => openRun(run)}>
          <span>
            <strong>{run.workflow}</strong>
            <br />
            <small className="muted">{new Date(run.dispatched).toLocaleString()}</small>
          </span>
          <RunMark run={run} />
        </button>
      ))}
      {choosing && <DispatchB task={task} onClose={() => setChoosing(false)} />}
    </section>
  )
}

/** Pick a Workflow, read what it will do and what text you approve, then Dispatch. */
function DispatchB({ task, onClose }: { task: Task; onClose: () => void }) {
  const { options } = useDispatchOptions(task)
  const [file, setFile] = useState<string | null>(null)
  const chosen = options.find((o) => o.workflow.file === file)
  return (
    <div className="p-overlay p-modal-back">
      <div role="dialog" aria-label="Run a Workflow" className="popover p-modal p-stack">
        <div className="p-row p-spread">
          <h3>{chosen ? chosen.workflow.name : 'Run a Workflow'}</h3>
          <button type="button" onClick={onClose}>
            Close
          </button>
        </div>
        {!chosen &&
          options.map(({ workflow, refused }) => (
            <button
              key={workflow.file}
              type="button"
              className="p-list-row"
              disabled={refused !== null}
              onClick={() => setFile(workflow.file)}
            >
              <span>
                <strong>{workflow.name}</strong>
                <br />
                <small className={refused ? 'p-error' : 'muted'}>
                  {refused ?? workflow.description}
                </small>
              </span>
            </button>
          ))}
        {chosen && (
          <>
            <p className="muted">{chosen.workflow.file}</p>
            <pre className="p-outline">{chosen.workflow.outline.join('\n')}</pre>
            <details open>
              <summary>The text you approve</summary>
              <pre className="p-plain">
                {task.title}
                {'\n\n'}
                {task.body}
                {task.issue_number !== null && '\n\n+ 2 Comments (octocat, you)'}
              </pre>
            </details>
            <div className="p-row">
              <button type="button" onClick={() => setFile(null)}>
                Back
              </button>
              <button
                type="button"
                data-variant="primary"
                onClick={() => {
                  openRun(dispatch(chosen.workflow, task))
                  onClose()
                }}
              >
                Dispatch
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

export function HeaderB() {
  const { runs } = useStore()
  const [open, setOpen] = useState(false)
  const projects = useProjects().data
  const waiting = runs.filter(
    (r) => needsYou(r) && taskRuns(runs, r.taskId)[0].id === r.id,
  ).length
  const list = runs
    .filter((r) => unfinished(r) || (needsYou(r) && taskRuns(runs, r.taskId)[0].id === r.id))
    .sort((a, b) => Number(needsYou(b)) - Number(needsYou(a)))
  return (
    <div className="p-menu">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        Runs{waiting ? ` · ${waiting} need you` : ''}
      </button>
      {open && (
        <section aria-label="Runs" className="popover p-menu-list p-stack">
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
                  {projects?.find((p) => p.id === run.projectId)?.name} · {run.workflow}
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

export function OverlayB() {
  const { open, runs } = useStore()
  const run = runs.find((r) => r.id === open?.runId)
  if (!run) return null
  return <RunPage key={`${run.id}-${open?.stepId}`} run={run} stepId={open?.stepId} />
}

function RunPage({ run, stepId }: { run: Run; stepId?: string }) {
  const narrow = useNarrowScreen()
  const task = useTask(run.taskId).data
  // In the phone layout nothing is chosen at first, so the outline shows, unless a Step was asked
  // for, as by a Gate's Notification.
  const [chosen, setChosen] = useState<string | null>(stepId ?? null)
  const selected =
    allSteps(run).find((s) => s.id === chosen) ?? (narrow ? undefined : currentStep(run))
  return (
    <div className="p-overlay full-view p-b-page">
      <div className="view-bar p-row p-spread p-bar">
        <button type="button" onClick={() => (narrow && chosen ? setChosen(null) : closeRun())}>
          ← {narrow && chosen ? 'Steps' : 'Board'}
        </button>
        <span className="p-title">
          <strong>{task?.title ?? run.taskTitle}</strong>
          <br />
          <small>
            {run.workflow} · <RunMark run={run} />
          </small>
        </span>
        <CancelButton run={run} />
      </div>
      {run.reason && !(narrow && chosen) && (
        <p className={`p-strip ${run.state === 'failed' ? 'p-error' : 'muted'}`}>{run.reason}</p>
      )}
      <ReviewNotice run={run} />
      <div className="p-b-body">
        {!(narrow && selected) && (
          <nav aria-label="Steps" className="p-b-outline">
            <Outline steps={run.steps} selected={selected?.id} onPick={setChosen} />
          </nav>
        )}
        {selected && <StepPane key={selected.id} run={run} step={selected} />}
      </div>
    </div>
  )
}

function Outline({
  steps,
  selected,
  onPick,
}: {
  steps: Step[]
  selected?: string
  onPick: (id: string) => void
}) {
  return (
    <ul className="p-outline-list">
      {steps.map((step) => (
        <li key={step.id}>
          <button
            type="button"
            aria-current={step.id === selected || undefined}
            data-state={step.state}
            onClick={() => onPick(step.id)}
          >
            <StepMark state={step.state} /> {step.id}
          </button>
          {step.branches
            ?.filter((b) => b.steps.length > 0)
            .map((branch) => (
              <div key={branch.label} className="p-branch" data-taken={String(branch.taken)}>
                <small className="muted">
                  {branch.label}
                  {branch.taken === false && ' (skipped)'}
                </small>
                {branch.taken !== false && (
                  <Outline steps={branch.steps} selected={selected} onPick={onPick} />
                )}
              </div>
            ))}
        </li>
      ))}
    </ul>
  )
}

function StepPane({ run, step }: { run: Run; step: Step }) {
  const tabs = ['Result', ...(step.attempts ? ['Log'] : []), ...(step.input ? ['Input'] : [])]
  const [tab, setTab] = useState(step.state === 'running' && step.attempts ? 'Log' : 'Result')
  const [n, setN] = useState<number | null>(null)
  const attempt = step.attempts?.find((a) => a.n === n) ?? step.attempts?.at(-1)
  return (
    <article className="p-b-step p-stack">
      <div>
        <h2>
          <StepMark state={step.state} /> {step.id}
        </h2>
        <span className="muted">
          {TYPE_LABEL[step.type]} · {STEP_LABEL[step.state]} · {step.summary}
        </span>
      </div>
      <div className="p-row" role="tablist">
        {tabs.map((name) => (
          <button key={name} type="button" aria-pressed={tab === name} onClick={() => setTab(name)}>
            {name}
          </button>
        ))}
        {step.attempts && step.attempts.length > 1 && (
          <select
            aria-label="Attempt"
            value={attempt!.n}
            onChange={(e) => setN(Number(e.target.value))}
          >
            {step.attempts.map((a) => (
              <option key={a.n} value={a.n}>
                Attempt {a.n}
              </option>
            ))}
          </select>
        )}
      </div>
      {attempt && <AttemptLine attempt={attempt} />}
      {tab === 'Result' && (
        <>
          {attempt?.reason && <p className="p-error">{attempt.reason}</p>}
          {step.gate && <GateForm run={run} step={step} />}
          <EndedActions run={run} step={step} />
          {step.output && <Fields values={step.output} />}
          {step.branches && (
            <Fields
              values={Object.fromEntries(
                step.branches.map((b) => [
                  b.label,
                  b.taken === true ? 'taken' : b.taken === false ? 'skipped' : 'undecided',
                ]),
              )}
            />
          )}
          <Conversation run={run} step={step} />
        </>
      )}
      {tab === 'Log' && attempt && <Log attempt={attempt} />}
      {tab === 'Input' && <pre className="p-plain">{step.input}</pre>}
    </article>
  )
}
