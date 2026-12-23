import { Fragment, useContext, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { ProblemText } from './ProblemText'
import { ApiError } from '../api/client'
import { PullRequestSection } from '../tasks/PullRequestSection'
import { noteByWhom } from '../tasks/timeline'
import { useModels } from '../tasks/api'
import { useAgentName } from '../agents/api'
import { DESK_PATH, goBackOrHome, navigate, openRun, useRunPageId } from '../navigation'
import { runIdOfPath } from '../routes'
import { runTimeline, type ChildLine, type PassView, type TimelineRow } from './runTimeline'
import { waitingPass } from './repeatPasses'
import { usePanes } from '../layout'
import { isTextField, useDeskKeys } from '../shortcuts'
import { evidencePlacement, type Panes } from '../panes'
import {
  useAccept,
  useAnswer,
  useAttemptLog,
  useCancelRun,
  useEvidence,
  useExtendTime,
  useIssueChange,
  useOldBranch,
  useReplyToAsking,
  useResumeAttempt,
  useRetry,
  useRun,
  useRunText,
  useParentRetry,
  useSteer,
  useTaskRuns,
  type ApprovedTaskText,
  type Run,
  type RunAttempt,
  type RunStep,
} from './api'
import { ApprovedText } from './DispatchSheet'
import { childrenToSend, isIssueChanged, parentRetryView } from './parentRetry'
import { conflictRows, diffRows, evidenceSections, type EvidenceSection } from './evidence'
import { assessmentChangeLines, trackHandover } from './trackRun'
import { gateSheet, resolutionsAfterGate } from './gateSheet'
import { Resolutions } from './Resolutions'
import { useNow } from '../useNow'
import { isTimeLimitWanted, onTimeLimitFocus, takeTimeLimitFocus } from './timeLimitFocus'
import {
  acceptOffer,
  checksWaitLine,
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
import { forgetRunDrafts, useRunDraft } from './runDrafts'
import { PhoneRunBar, PhoneTabs, PhoneWaitingBar, Refusal } from './phoneRun'
import { phonePanelId, phoneTabId, RunTabContext, type PhoneTab } from './phoneTabs'
import { TrackPicksButton } from './TrackPicksButton'
import { limitsToSend, type FailureDock, type LimitFields } from './failureDock'
import { answerToSend, type GateDock } from './gateDock'
import {
  ANSWER_MAX_LENGTH,
  type AskingDock,
  answerReply,
  carryOnReply,
  carryOnWarning,
  recommendedBlocked,
  recommendedReply,
  refusedReply,
} from './askingDock'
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
          <strong className="run-page-title">{header.taskTitle}</strong>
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
              key={row.key}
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

/**
 * The evidence of a Run: what cdeck chooses to show for what the Run is. Nothing is read until it
 * is opened, and then only once, so the polls of the Run do not read it again.
 */
function EvidencePart({ run }: { run: Run }) {
  const [open, setOpen] = useState(false)
  if (evidenceSections(run).length === 0) return null
  return (
    <details
      className="run-evidence"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>Evidence</summary>
      {open && <EvidenceBlocks run={run} />}
    </details>
  )
}

/** Every part of a Run's evidence, in order. With none, a line says so. */
function EvidenceBlocks({ run }: { run: Run }) {
  const sections = evidenceSections(run)
  if (sections.length === 0) return <p className="muted">There is no evidence for this Run.</p>
  return (
    <div className="run-stack">
      {sections.map((section) => (
        <EvidenceBlock key={section.kind} run={run} section={section} />
      ))}
    </div>
  )
}

function EvidenceBlock({ run, section }: { run: Run; section: EvidenceSection }) {
  switch (section.kind) {
    case 'diff':
      return <DiffEvidence runId={run.id} />
    case 'pull-request':
      return (
        <PullRequestSection
          taskId={run.task_id}
          hasBranch
          unfinishedRun={isUnfinished(run.state)}
        />
      )
    case 'issue':
      return <IssueEvidence run={run} />
    case 'summary':
      return (
        <section aria-label="Summary">
          <strong>Latest summary</strong>
          <pre className="run-plain">{section.text}</pre>
        </section>
      )
    case 'plan-limits':
      return (
        <section aria-label="Plan limits">
          {section.lines.map((line) => (
            <p key={line} className="muted">
              {line}
            </p>
          ))}
        </section>
      )
    case 'questions':
      return (
        <section aria-label="Questions">
          <strong>Questions</strong>
          <p className="run-gate-message">{section.text}</p>
        </section>
      )
    case 'delegations':
      return (
        <section aria-label="Delegate list">
          {section.items.map((delegation) => (
            <div key={delegation.heading} className="run-delegation">
              <p>{delegation.heading}</p>
              {delegation.problem && <p role="alert">{delegation.problem}</p>}
              <ol>
                {delegation.items.map((item, index) => (
                  <li key={index}>
                    <strong>{item.title}</strong>
                    {item.body && <pre>{item.body}</pre>}
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </section>
      )
    case 'track-change':
      return (
        <dl aria-label="Track change" className="run-gate-message">
          <dt>Assessment before</dt>
          <dd>{section.view.before}</dd>
          <dt>Assessment after</dt>
          <dd>{section.view.after}</dd>
          <dt>Track</dt>
          <dd>{section.view.change}</dd>
          <dt>Rule that matched</dt>
          <dd>{section.view.rule}</dd>
          <dt>Reason, from the Agent</dt>
          <dd>{section.view.reason}</dd>
          <dt>Workflow that would run</dt>
          <dd>{section.view.workflow}</dd>
        </dl>
      )
    case 'failure':
      return (
        <p className="run-failure" role="note">
          {section.reason}
        </p>
      )
    case 'limits':
      return <p className="muted">Limits: {section.text}</p>
  }
}

function DiffEvidence({ runId }: { runId: number }) {
  const evidence = useEvidence(runId, true)
  if (evidence.isPending) return <p>Reading…</p>
  if (evidence.error) return <p role="alert">{evidence.error.message}</p>
  const rows = diffRows(evidence.data)
  const conflicts = conflictRows(evidence.data)
  return (
    <section aria-label="Changed files">
      {(conflicts.lines.length > 0 || conflicts.unchecked) && (
        <div className="run-stack" aria-label="Conflicts with other Tasks">
          {conflicts.unchecked && <p className="muted">{conflicts.unchecked}</p>}
          {conflicts.lines.length > 0 && (
            <ul className="run-plain">
              {conflicts.lines.map((line) => (
                <li key={line.taskId} className="run-failure">
                  {line.runId !== null ? (
                    <button type="button" onClick={() => openRun(line.runId!)}>
                      {line.text}
                    </button>
                  ) : (
                    line.text
                  )}{' '}
                  in{' '}
                  {line.files.map((file, i) => (
                    <span key={file}>
                      {i > 0 && ', '}
                      <code>{file}</code>
                    </span>
                  ))}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <p>{rows.total}</p>
      <ul className="run-plain">
        {rows.files.map((file) => (
          <li key={file.path}>
            <code>{file.path}</code> <small>{file.text}</small>
          </li>
        ))}
      </ul>
    </section>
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

/** The Task’s text as it reads now, its Notes and Issue Comments too, and a warning if it changed
 * since you approved. */
function IssueEvidence({ run }: { run: Run }) {
  const issue = useRunText(run.id)
  const change = useIssueChange(run.id, true, run.asking?.attempt_id)
  if (issue.isPending) return <p>Reading…</p>
  if (issue.error) return <p role="alert">{issue.error.message}</p>
  const text = issue.data
  return (
    <section aria-label="Task text" className="run-stack">
      {change.data?.changed && (
        <p className="run-warning" role="status">
          {TEXT_CHANGED_WARNING} You can still answer.
        </p>
      )}
      <strong>{text.title}</strong>
      <pre className="run-plain">{text.body || '(no body)'}</pre>
      {text.notes?.map((note, index) => (
        <div key={`note-${index}`}>
          <small className="muted">Note by {noteByWhom(note)}</small>
          <pre className="run-plain">{note.text}</pre>
        </div>
      ))}
      {text.comments?.map((comment, index) => (
        <div key={index}>
          <small className="muted">{comment.author ?? 'unknown'}</small>
          <pre className="run-plain">{comment.text}</pre>
        </div>
      ))}
    </section>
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
          <ol>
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

/**
 * Pinned at the bottom of a Failed or Cancelled Run: the reason, and **Retry from** the Step where
 * it ended, with its limits to raise. Retrying is an Approval, so for a Linked Task it shows the Issue text as it
 * is now and sends it back, as Dispatch does. Nothing is retried but by this button.
 */
function FailureDockBody({
  run,
  dock,
  draftKey,
}: {
  run: Run
  dock: FailureDock
  draftKey: string
}) {
  const retry = useRetry(run.id)
  const [edited, setEdited] = useRunDraft<Partial<LimitFields>>(run.id, draftKey, {})
  const [problem, setProblem] = useState<string | null>(null)
  const issue = useRunText(run.id)
  const fields = { ...dock.fields, ...edited }
  const last = run.retry.offered ? run.retry.base_limits : {}
  const waiting = !issue.data || issue.isError
  const approved = issue.data ?? null
  const joinRetry = useParentRetry(run.id, run.retry.offered && run.retry.brings_children)
  const plan = parentRetryView(joinRetry.data)
  const changed = isIssueChanged(retry.error)
  // The set or the texts changed: read them again, so that what is approved is what is shown.
  useEffect(() => {
    if (changed) {
      void joinRetry.refetch()
      void issue.refetch()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [changed, retry.submittedAt])

  function submit() {
    const sending = limitsToSend(fields, last)
    if (sending.error !== undefined) return setProblem(sending.error)
    setProblem(null)
    retry.mutate({ limits: sending.limits, approved, ...(plan && { children: childrenToSend(plan) }) })
  }

  return (
    // With a second choice after Retry nothing is pinned in the phone layout: it would hide it.
    <footer className="run-dock" aria-label={dock.outcome} data-pins={!acceptOffer(run) || undefined}>
      <div className="run-dock-sheet">
        <p className="run-failure" role="alert">
          <strong>
            {dock.outcome} at {dock.stepKey}.
          </strong>{' '}
          {dock.reason}
        </p>
        <details>
          <summary>Text you approve by retrying</summary>
          {issue.isPending && <p>Reading…</p>}
          {issue.data && <ApprovedText approved={issue.data} />}
        </details>
        {issue.error && <p role="alert">{issue.error.message}</p>}
        {plan && <ParentRetryList plan={plan} />}
      </div>
      <div className="run-dock-foot">
        <form
          className="run-row"
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
        >
          {dock.names.some((name) => dock.fields[name] !== '') &&
            dock.names.map((name) => (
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
        {problem && <Refusal>{problem}</Refusal>}
        {retry.error && (
          <Refusal>
            {changed
              ? 'Some of the text changed. The list above is read again: look it over, then Retry.'
              : retry.error.message}
          </Refusal>
        )}
      </div>
      <AcceptOffer run={run} waiting={waiting} approved={approved} />
    </footer>
  )
}

/**
 * The Child Runs a Parent's Retry brings back, each with its text collapsed as a Linked Task's is,
 * and those that stay Cancelled with why. One press of Retry approves them all.
 */
function ParentRetryList({ plan }: { plan: NonNullable<ReturnType<typeof parentRetryView>> }) {
  return (
    <section aria-label="Child Runs" className="run-stack">
      {plan.warning && <p role="alert">{plan.warning}</p>}
      {plan.returning.length > 0 && (
        <>
          <h3 className="run-heading">Come back with this Retry</h3>
          <ul className="run-stack">
            {plan.returning.map((child) => (
              <li key={child.taskId}>
                <details>
                  <summary>{child.title}</summary>
                  <ApprovedText approved={child.text} />
                </details>
              </li>
            ))}
          </ul>
        </>
      )}
      {plan.excluded.length > 0 && (
        <>
          <h3 className="run-heading">Stays Cancelled</h3>
          <ul className="run-stack">
            {plan.excluded.map((child) => (
              <li key={child.taskId}>
                <strong>{child.title}</strong>: {child.reason}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

/**
 * Offered only where a Step failed solely because branches or tags changed: each ref's old and
 * new value, and **Accept**, which counts the Step as succeeded and carries the Run on. Nothing is
 * restored, and Accepting is an Approval, so for a Linked Task it sends the Issue text shown above.
 */
function AcceptOffer({
  run,
  waiting,
  approved,
}: {
  run: Run
  waiting: boolean
  approved: ApprovedTaskText | null
}) {
  const offer = acceptOffer(run)
  const accept = useAccept(run.id)
  if (!offer) return null
  return (
    <section aria-label="Accept">
      <p className="run-warning" role="status">
        These branches or tags changed while {offer.stepKey} ran. cdeck restores nothing.
        {offer.note && ` ${offer.note}`}
      </p>
      <ul className="run-plain">
        {offer.changes.map((change) => (
          <li key={change.ref}>
            <code>{change.ref}</code> {change.kind}:{' '}
            {change.old ?? 'did not exist'} → {change.new ?? 'deleted'}
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={waiting || accept.isPending}
        onClick={() => accept.mutate({ approved })}
      >
        Accept these changes and carry on
      </button>
      {accept.error && <Refusal>{accept.error.message}</Refusal>}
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

/**
 * Pinned at the bottom of a Run At a Gate: the message, the answers, an optional note and, if the
 * Issue changed since you approved it, a warning that does not stop you. Your Answer is final.
 */
function GateDockBody({ run, dock, draftKey }: { run: Run; dock: GateDock; draftKey: string }) {
  const answer = useAnswer(run.id)
  const change = useIssueChange(run.id, run.issue_number !== null)
  const [note, setNote] = useRunDraft(run.id, draftKey, '')
  const [problem, setProblem] = useState<string | null>(null)
  // Chosen by key, and sent only by Ctrl/Cmd+Enter.
  const [picked, setPicked] = useState<string | null>(null)
  useDeskKeys((action) => {
    if (action.type === 'pick') setPicked(dock.answers[action.index] ?? picked)
    if (action.type === 'send' && !answer.isPending) submit(picked)
  })

  function submit(picked: string | null) {
    const sending = answerToSend(picked, note, dock.answers)
    if (sending.error !== undefined) return setProblem(sending.error)
    setProblem(null)
    answer.mutate({ answer: sending.answer, note: sending.note })
  }

  const sheet = gateSheet(dock)
  const pass = waitingPass(run.steps, dock.stepKey)
  return (
    <footer className="run-dock" data-kind="gate" aria-label="At a Gate">
      <div className="run-gate-sheet">
        {pass && <p className="muted">{pass}</p>}
        <p className="run-gate-message">{sheet.wants}</p>
        {sheet.effects.length > 0 && (
          <dl className="run-gate-effects" aria-label="What each Answer will do">
            {sheet.effects.map(({ answer, effect }) => (
              <Fragment key={answer}>
                <dt>{answer}</dt>
                <dd>{effect}</dd>
              </Fragment>
            ))}
          </dl>
        )}
        {sheet.conflicts && <Resolutions view={sheet.conflicts} />}
        {sheet.evidence.map((section) => (
          <details key={section.title} open={section.open}>
            <summary>{section.title}</summary>
            {section.problem && <p role="alert">{section.problem}</p>}
            {section.items ? (
              <ol className="run-delegation">
                {section.items.map((item, index) => (
                  <li key={index}>
                    <strong>{item.title}</strong>
                    {item.body && <pre>{item.body}</pre>}
                  </li>
                ))}
              </ol>
            ) : (
              section.lines.map((line, index) => (
                <p key={index} className="run-gate-message">
                  {line}
                </p>
              ))
            )}
            {section.trackPicks && <TrackPicksButton projectId={run.project_id} />}
          </details>
        ))}
        {change.data?.changed && (
          <p className="run-warning" role="status">
            The Task’s text has changed since you approved it. You can still answer.
          </p>
        )}
      </div>
      <div className="run-gate-answers">
        <label className="run-limit">
          Note (optional)
          <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <div className="run-row">
          {sheet.answers.map((text) => (
            <button
              key={text}
              type="button"
              disabled={answer.isPending}
              aria-pressed={text === picked}
              onClick={() => submit(text)}
            >
              {text}
            </button>
          ))}
        </div>
        <p className="muted">Your Answer is final.</p>
        {problem && <Refusal>{problem}</Refusal>}
        {answer.error && <Refusal>{answer.error.message}</Refusal>}
      </div>
    </footer>
  )
}

/** The Asking dock, and the refusal of a reply, which stays on the page where the dock goes. */
function AskingDockHost({
  run,
  dock,
  phone,
}: {
  run: Run
  dock: AskingDock | null
  phone: boolean
}) {
  // Held here, as a refused reply reads the Run afresh, which may replace or remove the dock.
  const reply = useReplyToAsking(run.id)
  // By round, so that what was typed for one is never sent for the next.
  const [drafts, setDrafts] = useRunDraft<Record<number, string>>(run.id, 'answers', {})
  // The last reply that was refused, as a resize that mounts the page anew forgets the reply.
  const [lastRefused, setLastRefused] = useRunDraft<Parameters<typeof refusedReply>[1] | null>(
    run.id,
    'refused',
    null,
  )
  const { mutate } = reply
  const send: typeof mutate = (sending) => {
    setLastRefused(null)
    mutate(sending, { onError: (error) => setLastRefused({ error, variables: sending }) })
  }
  const refused = lastRefused && refusedReply(dock, lastRefused, drafts)
  const refusal = refused && (
    <>
      <Refusal>{refused.message}</Refusal>
      {refused.kept !== null && (
        <label className="run-limit">
          What you typed, which was not sent
          <textarea rows={3} readOnly value={refused.kept} />
        </label>
      )}
    </>
  )
  if (dock) {
    return (
      <AskingDockBody
        key={dock.attemptId}
        run={run}
        dock={dock}
        sending={reply.isPending}
        onSend={send}
        phone={phone}
        text={drafts[dock.attemptId] ?? ''}
        setText={(text) => setDrafts({ ...drafts, [dock.attemptId]: text })}
        refusal={refusal}
      />
    )
  }
  return (
    refusal && (
      <footer className="run-dock" data-kind="asking" data-refusal aria-label="Reply refused">
        {refusal}
      </footer>
    )
  )
}

/**
 * Pinned at the bottom of an Asking Run: the questions as plain text, a box for your Answer,
 * **Answer** and **Go with recommended**, which run the Step again, and **Carry on without
 * answering**, which lets the Step succeed as it stands, or, as the page then says at the button,
 * fails a Combine step. Each acts at once and is final. If the Issue changed since you approved it, a warning says so and does not stop you.
 */
function AskingDockBody({
  run,
  dock,
  sending,
  onSend,
  phone,
  text,
  setText,
  refusal,
}: {
  run: Run
  dock: AskingDock
  /** Whether a reply is on its way. */
  sending: boolean
  onSend: (reply: Parameters<ReturnType<typeof useReplyToAsking>['mutate']>[0]) => void
  phone: boolean
  text: string
  setText: (text: string) => void
  refusal: ReactNode
}) {
  // Read afresh for each round.
  const change = useIssueChange(run.id, run.issue_number !== null, dock.attemptId)
  const answer = answerReply(dock, text)
  const recommended = recommendedReply(dock, text)
  const blocked = recommendedBlocked(dock, text)
  const warning = carryOnWarning(dock)
  const warningId = useId()
  const pass = waitingPass(run.steps, dock.stepKey)
  useDeskKeys((action) => {
    if (action.type === 'send' && answer && !sending) onSend(answer)
  })
  return (
    <footer className="run-dock" data-kind="asking" data-pins aria-label="Asking">
      <div className="run-dock-sheet">
        {pass && <p className="muted">{pass}</p>}
        <p className="run-gate-message">{dock.questions}</p>
        {change.data?.changed && (
          <p className="run-warning" role="status">
            The Task’s text has changed since you approved it. You can still answer.
          </p>
        )}
      </div>
      <div className="run-dock-foot">
        <form
          className="run-stack"
          onSubmit={(e) => {
            e.preventDefault()
            if (answer) onSend(answer)
          }}
        >
          <label className="run-limit">
            Your Answer
            <textarea
              // Where the phone's box can't grow with its text, it is two lines and scrolls.
              rows={phone ? 2 : 6}
              maxLength={ANSWER_MAX_LENGTH}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          <div className="run-row">
            <button type="submit" data-variant="primary" disabled={!answer || sending}>
              Answer
            </button>
            <button
              type="button"
              disabled={!recommended || sending}
              onClick={() => recommended && onSend(recommended)}
            >
              Go with recommended
            </button>
            <button
              type="button"
              disabled={sending}
              aria-describedby={warning ? warningId : undefined}
              onClick={() => onSend(carryOnReply(dock))}
            >
              Carry on without answering
            </button>
          </div>
          {warning && (
            <p id={warningId} className="muted">
              {warning}
            </p>
          )}
        </form>
        {blocked && <p className="muted">{blocked}</p>}
        <p className="muted">Your choice is final.</p>
        {refusal}
      </div>
    </footer>
  )
}

function StepEntry({ run, step, row }: { run: Run; step: RunStep; row: TimelineRow }) {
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
      {step.type === 'condition' && step.branch && (
        <p className="run-step-note">
          took <strong>{step.branch}</strong>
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
    <ol className="run-children" aria-label="Child Runs">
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
  const steer = useSteer(runId)
  const [message, setMessage] = useRunDraft(runId, `steer:${attempt.id}`, '')
  const [open, setOpen] = useState(attempt.state === 'running')
  const watching = attempt.state === 'running' && attempt.steering === 'pending'
  const log = useAttemptLog(runId, attempt.id, open, watching)
  const now = useNow(15_000)
  const figures = attemptFigures(attempt, now)
  const merge = mergeLine(attempt.merge)
  const round = attemptRound(attempt)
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
        {attempt.backend && `${attempt.backend} · ${attempt.model} · `}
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
            if (text && !steeringProblem(text)) steer.mutate({ attemptId: attempt.id, text }, { onSuccess: () => setMessage('') })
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
              disabled={Boolean(steeringProblem(message)) || steer.isPending}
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
