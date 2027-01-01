import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Icon } from '../icons'
import { IconButton } from '../IconButton'
import { heldNote } from '../workflows/runSummary'
import type { Task } from './api'
import { FinishChildrenDialog } from './FinishChildrenDialog'
import { intakeButtons, takeOnLine } from './intake'
import { refusalQuestion } from './refusals'
import { RunsDialog } from './RunsDialog'
import { TakeOnLine } from './TakeOnLine'
import { namedTask, taskNumber } from './taskNumber'
import type { Outcome, TakeOn, TakeOnSheet } from './useTakeOn'

/**
 * **Take on**, with **Take on without Triage** in its menu, and **Turn down**, in the place of
 * Start and Run for a Task in Intake (ADR-0082). Above them is what a press will do, and why they
 * are off when they are. A button that can't be used yet is `aria-disabled`, so that focus can
 * rest on it.
 */
export function IntakeActions({
  task,
  take,
  onOpenTask,
  onRead,
  onTakenOn,
}: {
  task: Task
  take: TakeOn
  onOpenTask: (taskId: number) => void
  /** The press of Take on was accepted. */
  onTakenOn: () => void
  /** Show the top of the text, which has changed. */
  onRead: () => void
}) {
  const { holder, own, sheet, state, takeOn, turnDown } = take
  const [menu, setMenu] = useState(false)
  const more = useRef<HTMLSpanElement>(null)
  const turnDownButton = useRef<HTMLButtonElement>(null)
  const pending = takeOn.isPending || turnDown.isPending
  const can = intakeButtons(task, { state, canTurnDown: take.canTurnDown, pending })
  const canTakeOn = can.takeOn
  const canTurnDown = can.turnDown
  const question = turnDown.error
    ? refusalQuestion(turnDown.error, (answer) => turnDown.mutate({ ...turnDown.variables, ...answer }))
    : null
  const focusMore = () => more.current?.querySelector('button')?.focus()

  function press(triage: boolean) {
    if (!canTakeOn || !sheet) return
    takeOn.mutate({ approved: sheet.approved, triage }, { onSuccess: onTakenOn })
  }

  function keep() {
    turnDown.reset()
    turnDownButton.current?.focus()
  }

  const error = takeOn.error ?? take.readError ?? (question ? null : turnDown.error)

  return (
    <div
      className="intake-actions"
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !menu) return
        e.stopPropagation() // so that it doesn't close the Task too
        setMenu(false)
        focusMore()
      }}
    >
      {!own && holder && (
        <div className="intake-held">
          <p>
            {taskNumber(task.number)} is in Intake with its Parent Task {namedTask(holder.number, holder.title)}.
            {!takeOnLine(task)?.waiting && ` Take ${taskNumber(holder.number)} on first.`}
          </p>
          <button type="button" onClick={() => onOpenTask(holder.id)}>
            Open {taskNumber(holder.number)}
          </button>
        </div>
      )}
      {error && state !== 'changed' && <p role="alert">{error.message}</p>}
      {take.unchecked && (
        <p role="status" className="muted">
          {take.unchecked}
        </p>
      )}
      {state === 'changed' && (
        <div className="intake-changed">
          {/* A refused press says why itself. */}
          <p role="alert">
            {takeOn.error?.message ??
              'The text changed since you were shown it. Read it before you go on.'}
          </p>
          <button
            type="button"
            onClick={() => {
              take.readAgain()
              onRead()
            }}
          >
            Read the new text
          </button>
        </div>
      )}
      {own && state === 'loading' && !take.readError && (
        <p role="status" className="loading-line">
          Reading the text…
        </p>
      )}
      {own && sheet && <WhatFollows sheet={sheet} />}
      <TakeOnLine task={task} />
      <div className="panel-actions">
        {own && (
          <>
            <button
              type="button"
              data-variant="primary"
              className="panel-primary"
              aria-disabled={!canTakeOn || undefined}
              onClick={() => press(true)}
            >
              <Icon name="check" />
              {takeOn.isPending ? 'Taking on…' : 'Take on'}
            </button>
            <span ref={more} className="intake-more">
              <IconButton
                icon="chevronDown"
                label="More ways to take on"
                expanded={menu}
                onClick={() => setMenu(!menu)}
              />
            </span>
          </>
        )}
        <button
          ref={turnDownButton}
          type="button"
          aria-disabled={!canTurnDown || undefined}
          onClick={() => {
            if (canTurnDown) turnDown.mutate({})
          }}
        >
          {turnDown.isPending ? 'Turning down…' : 'Turn down'}
        </button>
        {menu && own && (
          <div className="panel-actions-line" role="group" aria-label="More ways to take on">
            <button
              type="button"
              autoFocus
              aria-disabled={!canTakeOn || undefined}
              onClick={() => {
                if (!canTakeOn) return
                setMenu(false)
                focusMore()
                press(false)
              }}
            >
              Take on without Triage
            </button>
          </div>
        )}
      </div>
      <small className="intake-note">
        Turn down moves it to Done as wontfix.
        {task.issue_number !== null && ` Issue #${task.issue_number} stays open on GitHub.`}
      </small>
      {question?.kind === 'children' && (
        <FinishChildrenDialog refusal={question.refusal} onCancel={keep} onConfirm={question.answer} />
      )}
      {question?.kind === 'runs' && (
        <RunsDialog
          key={question.runs.map((r) => r.id).join(',')}
          runs={question.runs}
          act={question.act}
          onKeep={keep}
          onConfirm={question.answer}
        />
      )}
    </div>
  )
}

/** What Take on will do with this Task, said beforehand. */
function WhatFollows({ sheet }: { sheet: TakeOnSheet }) {
  const lines: ReactNode[] = []
  if (sheet.no_run_reason) lines.push(`No Run will begin: ${sheet.no_run_reason}`)
  else if (sheet.workflow_name) lines.push(`Take on begins ${sheet.workflow_name}.`)
  if (sheet.takes_along.length > 0) {
    lines.push(`It takes ${sheet.takes_along.map(taskNumber).join(', ')} on with it.`)
  }
  const held = sheet.workflow_name && heldNote(sheet.held_by)
  if (held) lines.push(held)
  return (
    <div className="intake-follows">
      {lines.map((line, index) => (
        <p key={index}>{line}</p>
      ))}
      {sheet.merges_without_you && (
        <p className="warning">
          This Run may merge its Pull request without you. Taking it on approves that.
        </p>
      )}
    </div>
  )
}

/** What was just done, where the buttons were; it takes the focus they had. */
export function IntakeOutcome({ outcome }: { outcome: Outcome }) {
  const said = useRef<HTMLParagraphElement>(null)
  useEffect(() => said.current?.focus(), [outcome])
  return (
    <div className="intake-outcome">
      <p ref={said} role="status" tabIndex={-1}>
        {outcome.message}
      </p>
    </div>
  )
}
