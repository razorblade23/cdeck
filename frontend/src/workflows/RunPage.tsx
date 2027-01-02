import { Fragment, useContext, useEffect, useId, useRef, useState } from 'react'
import { ProblemText } from './ProblemText'
import { ApiError } from '../api/client'
import { PullRequestSection } from '../tasks/PullRequestSection'
import { useModels } from '../tasks/api'
import { useAgentName } from '../agents/api'
import { DESK_PATH, goBackOrHome, navigate, openRun, useRunPageId } from '../navigation'
import { runIdOfPath } from '../routes'
import { runTimeline, type ChildLine, type PassView, type TimelineRow } from './runTimeline'
import { usePanes } from '../layout'
import { isTextField, useDeskKeys } from '../shortcuts'
import { evidencePlacement, type Panes } from '../panes'
import {
  useAttemptLog,
  useCancelRun,
  useExtendTime,
  useIssueChange,
  useOldBranch,
  useResumeAttempt,
  useRun,
  useSteer,
  useTaskRuns,
  type Run,
  type RunAttempt,
  type RunStep,
} from './api'
import { AskingDockHost, FailureDockBody, GateDockBody } from './RunDocks'
import { EvidenceBlocks, EvidencePart } from './RunEvidence'
import { evidenceSections } from './evidence'
import { assessmentChangeLines, trackHandover } from './trackRun'
import { resolutionsAfterGate } from './gateSheet'
import { Resolutions } from './Resolutions'
import { RunFindings } from './RunFindings'
import { RunReadiness } from './RunReadiness'
import { useNow } from '../useNow'
import { isTimeLimitWanted, onTimeLimitFocus, takeTimeLimitFocus } from './timeLimitFocus'
import {
  checksWaitLine,
  branchTaken,
  combineView,
  mergeLine,
  mergeView,
  pullRequestName,
  resolvedLines,
  stepLabel,
} from './stepLines'
import { guardStop, skippedLine } from './guardStop'
import {
  attemptFigures,
  attemptLabel,
  attemptRanWith,
  attemptRound,
  attemptTime,
  endedBy,
  EXTEND_MINUTES,
  logLines,
  planLimitLines,
  resumeConfirmation,
  steeringComposer,
  steeringProblem,
  STEERING_LIMIT,
  verifyView,
} from './attemptLines'
import {
  isWaitingRun,
  oldBranchApplies,
  oldBranchWarning,
  runLinks,
  TEXT_CHANGED_WARNING,
  TEXT_UNREADABLE_WARNING,
  waitingKey,
} from './runSummary'
import { runPage } from './runPage'
import { forgetRunDrafts, steerDraftName, useRunDraft } from './runDrafts'
import { PhoneRunBar, PhoneTabs, PhoneWaitingBar } from './phoneRun'
import { phonePanelId, phoneTabId, RunTabContext, type PhoneTab } from './phoneTabs'
import { TrackPicksButton } from './TrackPicksButton'
import { isUnfinished, runStateLabel } from './runStates'

/** The page of the Run the address names, if it names one. */
export function RunPageHost() {
  const runId = useRunPageId()
  if (runId === null) return null
  return <RunPage key={runId} runId={runId} />
}

/**
 * The Run in the middle pane of the Desk, in two or three panes: the Run the address names, or a
 * line saying to pick one.
 */
export function RunPane() {
  const runId = useRunPageId()
  if (runId === null) {
    return (
      <p className="muted run-pane-empty" role="status">
        Pick an item from the Desk to see its Run here.
      </p>
    )
  }
  return <RunPage key={runId} runId={runId} inPane />
}

/**
 * The evidence of the Run the address names, as the third pane of the Desk. Read when the Run
 * is, then once.
 */
export function EvidencePane() {
  const runId = useRunPageId()
  if (runId === null) {
    return (
      <aside className="evidence-pane" aria-label="Evidence">
        <p className="muted">No Run is open.</p>
      </aside>
    )
  }
  return <EvidencePaneOf key={runId} runId={runId} />
}

function EvidencePaneOf({ runId }: { runId: number }) {
  const run = useRun(runId)
  return (
    <aside className="evidence-pane run-stack" aria-label="Evidence">
      {run.data ? <EvidenceBlocks run={run.data} /> : <p className="muted">Reading…</p>}
    </aside>
  )
}

/**
 * A Run's own page, at `/runs/<id>`: its header, then its Steps in order, each Agent step with a
 * fold for every Attempt, and what the Run needs of you pinned below.
 */
function RunPage({ runId, inPane = false }: { runId: number; inPane?: boolean }) {
  const panes = usePanes()
  useDeskKeys((action) => {
    if (action.type === 'close') navigate(DESK_PATH)
  })
  // Not on a resize, which mounts the page anew at the same address.
  useEffect(
    () => () => {
      if (runIdOfPath(window.location.pathname) !== runId) forgetRunDrafts(runId)
    },
    [runId],
  )
  const run = useRun(runId)
  const classes = ['run-page', panes === 1 && 'fits-phone', inPane && 'in-pane']
  return (
    <main aria-label="Run" className={classes.filter(Boolean).join(' ')}>
      {run.isPending &&
        (panes === 1 ? (
          <PhoneWaitingBar onClose={goBackOrHome}>Reading…</PhoneWaitingBar>
        ) : (
          <p className="run-pad">Reading…</p>
        ))}
      {run.error && (
        <div className="run-pad run-stack">
          <p role="alert">
            {run.error instanceof ApiError && run.error.status === 404
              ? 'This Run was not found.'
              : run.error.message}
          </p>
          <button type="button" onClick={goBackOrHome}>
            Close
          </button>
        </div>
      )}
      {run.data && <RunView run={run.data} panes={panes} />}
    </main>
  )
}

function RunView({ run, panes }: { run: Run; panes: Panes }) {
  const earlier = useTaskRuns(run.task_id).data ?? []
  const cancel = useCancelRun(run.id)
  const [showUnreached, setShowUnreached] = useState(false)
  const [view, setView] = useState<'run' | 'evidence'>('run')
  const placement = evidencePlacement(panes, evidenceSections(run).length > 0)
  // The evidence tab is gone when the Run has none to show.
  const onEvidenceTab = placement === 'tab' && view === 'evidence'
  // Each second, for the Child Runs still running.
  const now = useNow(1000)
  const timeline = runTimeline(run, showUnreached, now)
  const models = useModels()
  const { header, notes, dock, waits } = runPage(run, { models: models.data })
  const { track } = header
  const parentRunId = notes.cancelled?.parentRunId ?? null
  const phone = panes === 1
  const id = useId()
  const [tab, setTab] = useState<PhoneTab>('waiting')
  // What newly waits is shown first. The same thing read again leaves the tab as it is.
  const [shownKey, setShownKey] = useState(waits?.key)
  if (waits?.key !== shownKey) {
    setShownKey(waits?.key)
    setTab('waiting')
  }
  const tabbed = phone && waits !== null
  // The on-screen keyboard shrinks the page: the field being typed in stays in view.
  useEffect(() => {
    if (!phone) return
    const keepInView = () => {
      const field = document.activeElement
      if (isTextField(field)) field?.scrollIntoView({ block: 'nearest' })
    }
    window.addEventListener('resize', keepInView)
    return () => window.removeEventListener('resize', keepInView)
  }, [phone])
  const panel = (of: PhoneTab) =>
    tabbed
      ? {
          id: phonePanelId(id, of),
          role: 'tabpanel',
          'aria-labelledby': phoneTabId(id, of),
          tabIndex: 0,
          hidden: tab !== of,
        }
      : {}
  return (
    <RunTabContext value={{ hidden: tabbed && tab !== 'run', show: () => setTab('run') }}>
      {phone ? (
        <PhoneRunBar
          header={header}
          projectId={run.project_id}
          cancel={cancel}
          onClose={goBackOrHome}
        />
      ) : (
      <header className="run-bar">
        <div className="run-title">
          {/* Takes the focus once a Gate you answered is gone. */}
          <strong className="run-page-title" tabIndex={-1}>
            {header.taskTitle}
          </strong>
          <small className="run-page-meta">
            {header.workflow} ·{' '}
            <span className="run-state" data-state={header.state}>
              {header.stateLabel}
            </span>
          </small>
          <small className="run-page-track">
            Track: {track.track}
            {track.rule && ` · ${track.rule}`} · <TrackPicksButton projectId={run.project_id} />
          </small>
          {track.assessment && <small className="run-page-track">{track.assessment}</small>}
          {track.why && <TrackReason why={track.why} />}
        </div>
        {header.cancellable && (
          <button
            type="button"
            disabled={cancel.isPending}
            onClick={() => {
              if (window.confirm(header.cancelQuestion)) cancel.mutate()
            }}
          >
            Cancel Run
          </button>
        )}
        <button type="button" onClick={() => navigate(DESK_PATH)}>
          Close
        </button>
      </header>
      )}
      {tabbed && <PhoneTabs id={id} waiting={waits.label} selected={tab} onSelect={setTab} />}
      {placement === 'tab' && (
        <div className="run-tabs" role="tablist" aria-label="Run pane">
          {(['run', 'evidence'] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              role="tab"
              aria-selected={view === tab}
              onClick={() => setView(tab)}
            >
              {tab === 'run' ? 'Run' : 'Evidence'}
            </button>
          ))}
        </div>
      )}
      {onEvidenceTab ? (
        <div className="run-body run-stack">
          <EvidenceBlocks run={run} />
        </div>
      ) : (
      <div className="run-body run-stack" {...panel('run')}>
        <RunReadiness
          runId={run.id}
          merged={run.steps.some((step) => mergeView(step) !== null)}
        />
        {notes.review && (
          <p className="run-warning" role="note">
            {notes.review}
          </p>
        )}
        {notes.review && (
          <PullRequestSection
            taskId={run.task_id}
            hasBranch
            unfinishedRun={isUnfinished(run.state)}
          />
        )}
        {/* The phone layout says it under the button. */}
        {cancel.error && !phone && <p role="alert">{cancel.error.message}</p>}
        {notes.cancelled && (
          <p className="muted">
            {notes.cancelled.text}
            {parentRunId != null && (
              <>
                {' '}
                <button type="button" onClick={() => openRun(parentRunId)}>
                  Open the Parent Run
                </button>
              </>
            )}
          </p>
        )}
        {notes.queued && <p className="muted">{notes.queued}</p>}
        <RunWarnings run={run} />
        {run.issue_edit_note && <p className="muted">{run.issue_edit_note}</p>}
        {notes.model && <p className="muted">{notes.model}</p>}
        <RunLinksSection run={run} />
        {placement === 'folded' && <EvidencePart run={run} />}
        {earlier.length > 1 && (
          <label className="run-earlier">
            <span className="muted">Earlier Runs</span>
            <select value={run.id} onChange={(e) => openRun(Number(e.target.value))}>
              {earlier.map((r) => (
                <option key={r.id} value={r.id}>
                  {/* The server's times are UTC, and say so with their Z. */}
                  {runStateLabel(r.state)} · {new Date(r.created_at).toLocaleString()}
                </option>
              ))}
            </select>
          </label>
        )}
        {notes.totalCost && <p className="muted">{notes.totalCost}</p>}
        <ol className="run-timeline" aria-label="Steps">
          {timeline.rows.map((row) => (
            <StepEntry
              // A Step that a Retry ran again has a row for each time.
              key={row.index}
              run={run}
              step={run.steps[row.index]}
              row={row}
            />
          ))}
        </ol>
        {timeline.rows.length === 0 && <p className="muted">Nothing has begun yet.</p>}
        {timeline.hasUnreached && (
          <label className="run-unreached-toggle">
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
            {timeline.unreached.map((row) => (
              <li key={row.key} data-state="not-reached">
                <div className="run-step-head">
                  <strong className="run-step-key">{row.key}</strong>
                  <small className="run-step-type">{stepLabel(row)}</small>
                </div>
                {row.detail && <small className="run-step-note">{row.detail}</small>}
              </li>
            ))}
          </ol>
        )}
        <RunFindings found={run.findings} projectId={run.project_id} />
      </div>
      )}
      <div className="run-waiting" {...panel('waiting')}>
        {dock?.kind === 'failure' && waits && (
          <FailureDockBody key={waits.key} run={run} dock={dock} draftKey={waits.key} />
        )}
        {dock?.kind === 'gate' && waits && (
          <GateDockBody key={waits.key} run={run} dock={dock} draftKey={waits.key} />
        )}
        <AskingDockHost run={run} dock={dock?.kind === 'asking' ? dock : null} phone={phone} />
      </div>
    </RunTabContext>
  )
}

/** What a Run warns of before its Steps are shown: for one waiting in the Queue, that its Task's
 * text changed since you approved it (or can't be told), and for any unfinished Run but a Child
 * Run, a branch made before a blocker was merged. */
function RunWarnings({ run }: { run: Run }) {
  const waiting = isWaitingRun(run)
  const round = waitingKey(run)
  const change = useIssueChange(run.id, waiting, round)
  const branch = useOldBranch(run.id, oldBranchApplies(run), round)
  const old = oldBranchWarning(branch.data?.blockers ?? [])
  return (
    <>
      {waiting && change.data?.changed === null && (
        <p className="muted" role="status">
          {TEXT_UNREADABLE_WARNING}
        </p>
      )}
      {waiting && change.data?.changed && (
        <p className="run-warning" role="status">
          {TEXT_CHANGED_WARNING} To give the Run the new text, Cancel it and Dispatch again.
        </p>
      )}
      {old && (
        <p className="run-warning" role="status">
          {old}
        </p>
      )}
    </>
  )
}

/** The Parent Run and Approval of a Child Run, and the Child Runs of a Parent Run. */
function RunLinksSection({ run }: { run: Run }) {
  const links = runLinks(run)
  const parent = links.parent
  const handover = trackHandover(run)
  const { carriedFrom, followOn } = handover
  const kept = assessmentChangeLines(run)
  const hasHandover =
    handover.change ||
    handover.note ||
    handover.followOn ||
    handover.carriedFrom ||
    kept.length > 0
  if (!parent && links.children.length === 0 && !hasHandover) return null
  return (
    <section aria-label="Linked Runs" className="run-stack">
      {handover.change && <p>Track change: {handover.change}</p>}
      {kept.map((line, index) => (
        <p key={index} className="run-assessment-change muted">
          {line}
        </p>
      ))}
      {handover.note && <p className="muted">{handover.note}</p>}
      {carriedFrom && (
        <p>
          <button type="button" onClick={() => openRun(carriedFrom.runId)}>
            {carriedFrom.text}
          </button>
        </p>
      )}
      {followOn && (
        <p>
          <button type="button" onClick={() => openRun(followOn.runId)}>
            {followOn.text}
          </button>
        </p>
      )}
      {parent && (
        <p>
          <button type="button" onClick={() => openRun(parent.runId)}>
            {parent.text}
          </button>
          {links.approval && <small className="muted"> {links.approval}</small>}
        </p>
      )}
      {links.children.length > 0 && (
        <>
          <strong>Child Runs</strong>
          <ol className="run-stack run-children">
            {links.children.map((child) => (
              <li key={child.runId}>
                <button
                  type="button"
                  onClick={() => openRun(child.runId)}
                >
                  {child.text}
                </button>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  )
}

/** Past this many characters the reason may run past two lines, and is folded to them. */
const FOLDED_REASON_LENGTH = 90

/**
 * Why the Run is on its Track, which may be an Agent's paragraph. The page's top stays put while
 * the timeline scrolls, so a long reason shows two lines, and all of it once pressed.
 */
function TrackReason({ why }: { why: string }) {
  const [whole, setWhole] = useState(false)
  if (why.length <= FOLDED_REASON_LENGTH) return <small className="run-track-reason">{why}</small>
  return (
    <button
      type="button"
      className="run-track-reason"
      aria-expanded={whole}
      onClick={() => setWhole(!whole)}
    >
      {why}
    </button>
  )
}

function StepEntry({ run, step, row }: { run: Run; step: RunStep; row: TimelineRow }) {
  const taken = branchTaken(step)
  const combined = combineView(step)
  const resolved = resolvedLines(step)
  const shownAtGate = resolutionsAfterGate(step)
  const merged = mergeView(step)
  const waitingForChecks = checksWaitLine(step)
  const latest = step.attempts.at(-1)
  const running = step.type === 'agent' && latest?.state === 'running' ? latest : null
  return (
    <li data-state={step.state}>
      <div className="run-step-head">
        <strong className="run-step-key">{step.key}</strong>
        <small className="run-step-type">{stepLabel(step)}</small>
        <span className="run-state run-step-state" data-state={step.state}>
          {step.state}
        </span>
      </div>
      {taken && (
        <p className="run-step-note">
          took <strong>{taken}</strong>
        </p>
      )}
      {combined && (
        <div>
          <p className="run-step-note">
            combined onto <strong>{combined.branch}</strong>
          </p>
          <ul aria-label="Combined Child Tasks">
            {combined.combined.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
          {combined.leftOut.length > 0 && (
            <>
              <p className="muted">left out, Cancelled</p>
              <ul aria-label="Left-out Child Tasks">
                {combined.leftOut.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      {resolved.length > 0 && (
        <div>
          <p className="muted">Conflicts an Agent resolved</p>
          <ul aria-label="Resolved Conflicts">
            {resolved.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </div>
      )}
      {waitingForChecks && <p className="run-step-note">{waitingForChecks}</p>}
      {merged && (
        <p className="run-step-note">
          merged{' '}
          <a href={merged.pullRequest} target="_blank" rel="noreferrer">
            {pullRequestName(merged.pullRequest)}
          </a>
          {merged.commit && (
            <>
              {' '}
              as commit <code>{merged.commit}</code>
            </>
          )}
          {merged.method && <> ({merged.method})</>}
        </p>
      )}
      {shownAtGate && (
        <details className="run-step-details">
          <summary>How an Agent resolved the Conflicts</summary>
          <Resolutions view={shownAtGate} />
        </details>
      )}
      {step.replaced && <p className="run-step-note">Replaced by a Retry: it runs again below.</p>}
      {step.state === 'skipped' && step.skip_reason && (
        <p className="run-step-note">{step.skip_reason}</p>
      )}
      {step.guard_message != null && <GuardStopNote run={run} step={step} />}
      {step.failure_message && (
        <div className="run-failure">
          <ProblemText message={step.failure_message} />
        </div>
      )}
      {row.children.length > 0 && <ChildRuns lines={row.children} />}
      {row.passes.length > 0 && <Passes run={run} passes={row.passes} />}
      {row.activity && (
        <p className="run-activity" title={row.activity.age}>
          {row.activity.line}
        </p>
      )}
      {running && <TimeLimit run={run} attempt={running} />}
      {(step.output || step.attempts.length > 0) && (
        <details className="run-step-details" open={row.expanded}>
          <summary>{row.expanded ? 'Running now' : 'Details'}</summary>
          {step.output && (
            <details>
              <summary>Result</summary>
              <pre className="run-plain" aria-label="Result">
                {JSON.stringify(step.output, null, 2)}
              </pre>
            </details>
          )}
          {step.attempts.map((attempt) => (
            <Fragment key={attempt.id}>
              <AttemptFold run={run} attempt={attempt} />
              <VerifyLine attempt={attempt} />
            </Fragment>
          ))}
        </details>
      )}
    </li>
  )
}

/** The Passes of a Repeat step, each a fold with its own Steps, the latest open. */
function Passes({ run, passes }: { run: Run; passes: PassView[] }) {
  return (
    <ol className="run-passes" aria-label="Passes">
      {passes.map((pass) => (
        <li key={pass.number}>
          <details className="run-pass" open={pass.open}>
            <summary>{pass.heading}</summary>
            <ol className="run-timeline" aria-label={pass.heading}>
              {pass.entries.map((entry) =>
                entry.kind === 'step' ? (
                  <StepEntry key={entry.index} run={run} step={run.steps[entry.index]} row={entry.row} />
                ) : (
                  <li key={entry.key} data-state="to-come">
                    <div className="run-step-head">
                      <strong className="run-step-key">{entry.key}</strong>
                      <small className="run-step-type">{entry.type}</small>
                      <span className="run-state run-step-state">{entry.label}</span>
                    </div>
                  </li>
                ),
              )}
            </ol>
          </details>
        </li>
      ))}
    </ol>
  )
}

/** The Child Runs a Delegate step began, each with its state, where its branch starts and its time. */
/** Where a Guard stopped the Run: its message, where Notify output shows, and what was Skipped. */
function GuardStopNote({ run, step }: { run: Run; step: RunStep }) {
  const stop = guardStop(run.steps)
  if (stop === null || stop.key !== step.key) return null
  const skipped = skippedLine(stop)
  return (
    <div className="run-step-note">
      <p>The Guard of this step stopped the Run.</p>
      <p>{stop.message}</p>
      {skipped && <p className="muted">{skipped}</p>}
    </div>
  )
}

function ChildRuns({ lines }: { lines: ChildLine[] }) {
  return (
    <ol className="run-stack run-children" aria-label="Child Runs">
      {lines.map((line) => (
        <li key={line.runId}>
          <button type="button" onClick={() => openRun(line.runId)}>
            {line.title}
          </button>{' '}
          <small className="muted">
            {line.state} · {line.base} · {line.time}
          </small>
        </li>
      ))}
    </ol>
  )
}

/**
 * How long the running Agent step has run against its time limit, read again every 15 s, with
 * +15 min and +30 min to raise the limit at once. The buttons show only where the step can be
 * given more time, and are disabled with the reason while it is being cancelled.
 */
function TimeLimit({ run, attempt }: { run: Run; attempt: RunAttempt }) {
  const now = useNow(15_000)
  const time = attemptTime(attempt, now)
  const extend = useExtendTime(run.id)
  const [pressed, setPressed] = useState<number | null>(null)
  const ref = useRef<HTMLDivElement>(null)
  const runTab = useContext(RunTabContext)
  const reached = time?.left === 'time limit reached'
  const offered = !reached && (attempt.can_extend || Boolean(attempt.extend_blocked))
  useEffect(() => {
    // Where a near-limit Notification was tapped: bring the buttons into view, and focus them.
    const land = () => {
      // Out of sight in the phone's other tab: shown first, and then landed on.
      if (runTab.hidden && ref.current && isTimeLimitWanted(run.id)) return runTab.show()
      if (!takeTimeLimitFocus(run.id) || !ref.current) return
      ref.current.scrollIntoView({ block: 'center' })
      const button = ref.current.querySelector<HTMLButtonElement>('button:not(:disabled)')
      ;(button ?? ref.current).focus()
    }
    land()
    return onTimeLimitFocus(land)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.id, runTab.hidden])
  if (!time) return null
  return (
    <div className="run-time" id="time-limit" ref={ref} tabIndex={-1}>
      <p className="run-time-line">
        {time.used}
        {time.left && (
          <>
            {' · '}
            <span className="run-time-left" data-near={time.near || undefined}>
              {time.left}
            </span>
          </>
        )}
      </p>
      {offered && (
        <div className="run-row" role="group" aria-label="Give this step more time">
          {EXTEND_MINUTES.map((minutes) => (
            <button
              key={minutes}
              type="button"
              disabled={!attempt.can_extend || extend.isPending}
              onClick={() => {
                setPressed(minutes)
                extend.mutate({ attemptId: attempt.id, minutes })
              }}
            >
              {extend.isPending && pressed === minutes ? 'Adding…' : `+${minutes} min`}
            </button>
          ))}
        </div>
      )}
      {offered && attempt.extend_blocked && <p className="run-time-note">{attempt.extend_blocked}</p>}
      {/* A refusal the note above already says, as when a cancel came first, isn't said twice. */}
      {extend.error && !(offered && extend.error.message === attempt.extend_blocked) && (
        <p className="run-time-error" role="alert">
          {extend.error.message}
        </p>
      )}
    </div>
  )
}

/**
 * What came of the Verify commands run after an Attempt: passed, in a line, or failed, in a fold
 * with each failing command and the uncommitted files.
 */
function VerifyLine({ attempt }: { attempt: RunAttempt }) {
  const view = verifyView(attempt.verification)
  if (!view) return null
  if (view.passed) return <p className="run-step-note">{view.line}</p>
  return (
    <details className="run-verify">
      <summary>{view.line}</summary>
      {view.commands.map((command, index) => (
        <div key={index}>
          <p>
            <code>{command.run}</code> <small className="muted">{command.ended}</small>
          </p>
          {command.output && (
            <pre className="run-plain" aria-label={`Output of ${command.run}`}>
              {command.output}
            </pre>
          )}
        </div>
      ))}
      {view.uncommitted.length > 0 && (
        <div>
          <p className="muted">Uncommitted files</p>
          <ul aria-label="Uncommitted files">
            {view.uncommitted.map((file) => (
              <li key={file}>
                <code>{file}</code>
              </li>
            ))}
          </ul>
        </div>
      )}
    </details>
  )
}

function AttemptFold({ run, attempt }: { run: Run; attempt: RunAttempt }) {
  const runId = run.id
  const resume = useResumeAttempt(runId)
  const agentName = useAgentName(attempt.agent)
  const steer = useSteer(runId, attempt.id)
  const [message, setMessage] = useRunDraft(runId, steerDraftName(attempt.id), '')
  const [open, setOpen] = useState(attempt.state === 'running')
  const log = useAttemptLog(runId, attempt.id, open, attempt.state)
  const now = useNow(15_000)
  const figures = attemptFigures(attempt, now)
  const merge = mergeLine(attempt.merge)
  const round = attemptRound(attempt)
  const ranWith = attemptRanWith(attempt)
  const lines = logLines(log.data?.events ?? [], undefined, attempt.state !== 'running')
  return (
    <details
      className="run-attempt"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>
        {attemptLabel(attempt)} · {attempt.state.replaceAll('_', ' ')} ·{' '}
        {figures.time} · {figures.spend}
      </summary>
      <p className="muted">
        {ranWith && `${ranWith} · `}
        {figures.turns} · {figures.tokens}
        {attempt.reset && ` · the Plan limit resets ${new Date(attempt.reset).toLocaleString()}`}
      </p>
      {planLimitLines(attempt.plan_limits).map((line) => (
        <p key={line} className="muted">
          {line}
        </p>
      ))}
      {attempt.note && <p className="muted">{attempt.note}</p>}
      {merge && <p className="muted">{merge}</p>}
      {attempt.reason && <p className="muted">{endedBy(attempt.reason)}</p>}
      {attempt.can_resume && (
        <p>
          <button
            type="button"
            disabled={resume.isPending}
            onClick={() => {
              if (window.confirm(resumeConfirmation(run.task_title, attempt.number, agentName))) {
                resume.mutate(attempt.id, { onSuccess: goBackOrHome })
              }
            }}
          >
            Resume in a Session
          </button>
        </p>
      )}
      {resume.error && <p role="alert">{resume.error.message}</p>}
      {round && (
        <dl className="run-round">
          <dt>Questions</dt>
          <dd>{round.questions}</dd>
          {round.answer !== null && (
            <>
              <dt>Your Answer</dt>
              <dd>{round.answer}</dd>
            </>
          )}
        </dl>
      )}
      <ol className="run-log" aria-label="Log">
        {lines.map((line, index) => (
          <li key={index} data-kind={line.kind} data-state={line.state}>
            {line.text}
            {line.state && (
              <small className="muted">
                {' '}
                · {line.time} · {line.state}
              </small>
            )}
            {!line.state && line.time && <small className="muted"> · {line.time}</small>}
          </li>
        ))}
        {open && log.isSuccess && lines.length === 0 && <li className="muted">Nothing yet.</li>}
      </ol>
      {steeringComposer(attempt) && (
        <form
          className="run-stack run-steer"
          aria-label="Steer"
          onSubmit={(e) => {
            e.preventDefault()
            const text = message.trim()
            if (text && !steeringProblem(text) && !steer.sending) steer.mutate(text)
          }}
        >
          <label className="run-limit">
            Steer this step
            <small className="muted">Acts after the Agent's current tool call.</small>
            <textarea
              rows={2}
              value={message}
              placeholder="The Agent reads it once its current tool call finishes."
              onChange={(e) => setMessage(e.target.value)}
            />
          </label>
          <div className="run-row">
            <button
              type="submit"
              data-variant="primary"
              disabled={Boolean(steeringProblem(message)) || steer.sending}
            >
              Send
            </button>
          </div>
          <p className="muted" role={message.trim().length > STEERING_LIMIT ? 'alert' : undefined}>
            {message.trim().length > STEERING_LIMIT
              ? steeringProblem(message)
              : `${message.trim().length} / ${STEERING_LIMIT} characters`}
          </p>
          {steer.error && <p role="alert">{steer.error.message}</p>}
        </form>
      )}
    </details>
  )
}
