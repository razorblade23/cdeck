import { Fragment, useEffect, useId, useState, type ReactNode } from 'react'
import { useDeskKeys } from '../shortcuts'
import { useProjectRepo } from '../projects/api'
import { Markdown } from '../markdown/Markdown'
import { markUnseen, showsAsWritten } from '../markdown/markdown'
import {
  useAccept,
  useAnswer,
  useIssueChange,
  useParentRetry,
  useReplyToAsking,
  useRetry,
  useRunText,
  type ApprovedTaskText,
  type Run,
} from './api'
import { ApprovedText } from './DispatchSheet'
import { childrenToSend, isIssueChanged, parentRetryView } from './parentRetry'
import { waitingPass } from './repeatPasses'
import { gateSheet } from './gateSheet'
import { Resolutions } from './Resolutions'
import { acceptOffer } from './stepLines'
import { useRunDraft } from './runDrafts'
import { refusalQuestion } from '../tasks/refusals'
import { FinishQuestions } from './FinishQuestions'
import { withAnswer } from './suggestion'
import { SuggestionAtGate } from './SuggestionAtGate'
import { useGateFocus } from './useGateFocus'
import { Refusal } from './phoneRun'
import { TrackPicksButton } from './TrackPicksButton'
import { limitsToSend, type FailureDock, type LimitFields } from './failureDock'
import { answerToSend, type GateDock } from './gateDock'
import { marksToSend, type Marks } from './gateFindings'
import { GateFindingsList } from './GateFindingsList'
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

/**
 * Pinned at the bottom of a Failed or Cancelled Run: the reason, and **Retry from** the Step where
 * it ended, with its limits to raise. Retrying is an Approval, so for a Linked Task it shows the Issue text as it
 * is now and sends it back, as Dispatch does. Nothing is retried but by this button.
 */
export function FailureDockBody({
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
        {dock.note && <p>{dock.note}</p>}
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
            Retry from {dock.fromKey}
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

/**
 * Pinned at the bottom of a Run At a Gate: the message, the answers, an optional note and, if the
 * Issue changed since you approved it, a warning that does not stop you. Your Answer is final.
 */
export function GateDockBody({ run, dock, draftKey }: { run: Run; dock: GateDock; draftKey: string }) {
  const answer = useAnswer(run.id)
  const change = useIssueChange(run.id, run.issue_number !== null)
  const [note, setNote] = useRunDraft(run.id, draftKey, '')
  const [marks, setMarks] = useRunDraft<Marks>(run.id, `${draftKey}:marks`, {})
  const [problem, setProblem] = useState<string | null>(null)
  // Chosen by key, and sent only by Ctrl/Cmd+Enter.
  const [picked, setPicked] = useState<string | null>(null)
  const focus = useGateFocus(answer.error)
  // A press that would finish the Task may be refused with a question, which is not an error.
  const question = answer.error
    ? refusalQuestion(answer.error, (more) => answer.mutate(withAnswer(answer.variables!, more)))
    : null
  useDeskKeys((action) => {
    if (action.type === 'pick') setPicked(dock.answers[action.index] ?? picked)
    if (action.type === 'send' && !answer.isPending) submit(picked)
  })

  function submit(picked: string | null) {
    const sending = answerToSend(picked, note, dock.answers, marksToSend(dock.findings, marks))
    if (sending.error !== undefined) return setProblem(sending.error)
    setProblem(null)
    focus.sent(sending.answer)
    answer.mutate({ answer: sending.answer, note: sending.note, findings: sending.findings })
  }

  const sheet = gateSheet(dock)
  const repo = useProjectRepo(run.project_id)
  const pass = waitingPass(run.steps, dock.stepKey)
  return (
    <footer ref={focus.dock} className="run-dock" data-kind="gate" aria-label="At a Gate">
      <div className="run-gate-sheet">
        {pass && <p className="muted">{pass}</p>}
        {sheet.wantsIsMessage ? (
          <div className="run-gate-text">
            <Markdown text={sheet.wants} projectId={run.project_id} repo={repo} concealNothing />
            {!showsAsWritten(sheet.wants) && (
              <details>
                <summary>As written</summary>
                <p className="run-gate-message">{markUnseen(sheet.wants)}</p>
              </details>
            )}
          </div>
        ) : (
          <p className={`run-gate-message${sheet.suggestion ? ' run-suggestion-question' : ''}`}>
            {sheet.wants}
          </p>
        )}
        {sheet.suggestion && (
          <SuggestionAtGate suggestion={sheet.suggestion} projectId={run.project_id} />
        )}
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
        {dock.findings && (
          <GateFindingsList findings={dock.findings} marks={marks} onMark={setMarks} />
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
              data-answer={text}
              disabled={answer.isPending}
              aria-pressed={text === picked}
              onClick={() => submit(text)}
            >
              {sheet.suggestion?.labels[text] ?? text}
            </button>
          ))}
        </div>
        <p className="muted">Your Answer is final.</p>
        {problem && <Refusal>{problem}</Refusal>}
        {answer.error && !question && <Refusal>{answer.error.message}</Refusal>}
      </div>
      <FinishQuestions
        question={question}
        onCancel={() => {
          focus.back()
          answer.reset()
        }}
      />
    </footer>
  )
}

/** The Asking dock, and the refusal of a reply, which stays on the page where the dock goes. */
export function AskingDockHost({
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
