// PROTOTYPE, throwaway (#212). Variant A, "In the panel": everything lives in the Task panel.
// The Workflow is shown whole, as the file's tree, and Steps open in place.
import { useState } from 'react'
import type { Task } from '../tasks/api'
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
  currentStep,
  dispatch,
  taskRuns,
  unfinished,
  useStore,
  type Run,
  type Step,
} from './store'

export function CardA({ task, onOpen }: { task: Task; onOpen: () => void }) {
  const run = taskRuns(useStore().runs, task.id)[0]
  if (!run || run.state === 'completed' || run.state === 'cancelled') return null
  return (
    <button type="button" className="p-card-line" onClick={onOpen}>
      <RunMark run={run} />
      <span className="muted"> · {currentStep(run)?.id}</span>
    </button>
  )
}

export function PanelA({ task }: { task: Task }) {
  const { runs } = useStore()
  const list = taskRuns(runs, task.id)
  const [picked, setPicked] = useState<number | null>(null)
  const run = list.find((r) => r.id === picked) ?? list[0]
  return (
    <section aria-label="Workflow" className="p-a">
      <h3>Workflow</h3>
      <DispatchA task={task} />
      {list.length > 1 && (
        <select
          aria-label="Run"
          value={run.id}
          onChange={(e) => setPicked(Number(e.target.value))}
        >
          {list.map((r, i) => (
            <option key={r.id} value={r.id}>
              {i === 0 ? 'Latest' : 'Earlier'} · {r.workflow} · {r.state} ·{' '}
              {new Date(r.dispatched).toLocaleString()}
            </option>
          ))}
        </select>
      )}
      {run && <RunA key={run.id} run={run} />}
    </section>
  )
}

function DispatchA({ task }: { task: Task }) {
  const { options, busy } = useDispatchOptions(task)
  const [file, setFile] = useState('')
  const chosen = options.find((o) => o.workflow.file === file)
  if (busy) return null
  return (
    <div className="p-stack">
      <div className="p-row">
        <select aria-label="Workflow" value={file} onChange={(e) => setFile(e.target.value)}>
          <option value="">Choose a Workflow…</option>
          {options.map(({ workflow, refused }) => (
            <option key={workflow.file} value={workflow.file}>
              {workflow.name}
              {refused ? ' (can’t run)' : ''}
            </option>
          ))}
        </select>
        <button
          type="button"
          data-variant="primary"
          disabled={!chosen || chosen.refused !== null}
          onClick={() => {
            dispatch(chosen!.workflow, task)
            setFile('')
          }}
        >
          Dispatch
        </button>
      </div>
      {chosen?.refused && <p role="alert">{chosen.refused}</p>}
      {chosen && !chosen.refused && <p className="muted">{chosen.workflow.description}</p>}
    </div>
  )
}

function RunA({ run }: { run: Run }) {
  const at = currentStep(run)
  return (
    <div className="p-stack">
      <div className="p-row p-spread">
        <span>
          <strong>{run.workflow}</strong> · <RunMark run={run} />
        </span>
        <CancelButton run={run} />
      </div>
      {run.reason && <p className={run.state === 'failed' ? 'p-error' : 'muted'}>{run.reason}</p>}
      <ReviewNotice run={run} />
      <Tree
        run={run}
        steps={run.steps}
        openId={unfinished(run) || run.state === 'failed' ? at?.id : undefined}
      />
    </div>
  )
}

function Tree({ run, steps, openId }: { run: Run; steps: Step[]; openId?: string }) {
  return (
    <ul className="p-tree">
      {steps.map((step) => (
        <Node key={step.id} run={run} step={step} openId={openId} />
      ))}
    </ul>
  )
}

function Node({ run, step, openId }: { run: Run; step: Step; openId?: string }) {
  const [chosen, setChosen] = useState<boolean | null>(null)
  const open = chosen ?? step.id === openId
  return (
    <li data-state={step.state}>
      <button type="button" className="p-node" aria-expanded={open} onClick={() => setChosen(!open)}>
        <StepMark state={step.state} />
        <span>
          <strong>{step.id}</strong> <small className="muted">{TYPE_LABEL[step.type]}</small>
          <br />
          <small>{step.summary}</small>
        </span>
      </button>
      {open && (
        <div className="p-detail">
          <span className="muted">{STEP_LABEL[step.state]}</span>
          {step.gate && <GateForm run={run} step={step} />}
          <EndedActions run={run} step={step} />
          {step.output && <Fields values={step.output} />}
          {step.attempts
            ?.slice()
            .reverse()
            .map((attempt, i) => (
              <details key={attempt.n} open={i === 0}>
                <summary>
                  <AttemptLine attempt={attempt} />
                </summary>
                {attempt.reason && <p className="p-error">{attempt.reason}</p>}
                <Log attempt={attempt} />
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
      )}
      {step.branches?.map((branch) => (
        <details
          key={`${branch.label}-${branch.taken}`}
          className="p-branch"
          data-taken={String(branch.taken)}
          open={branch.taken !== false}
        >
          <summary>
            {branch.label}
            {branch.taken === true && ' · taken'}
            {branch.taken === false && ' · skipped'}
          </summary>
          {branch.steps.length > 0 ? (
            <Tree run={run} steps={branch.steps} openId={openId} />
          ) : (
            <small className="muted">nothing to do</small>
          )}
        </details>
      ))}
    </li>
  )
}
