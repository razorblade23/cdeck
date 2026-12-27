import { useState } from 'react'
import { Icon } from '../icons'
import { useCancelContinueFresh, useContinueFresh, useLiveSessions } from './api'
import { continueFreshView, isWriting, WRITING_LABEL } from './continueFresh'

/**
 * Continue fresh for a Task with a live Session, in its panel: the button, with why it can't be
 * pressed or how the last one ended under it. While the handoff is written it says so, with
 * **Cancel**. Nothing for an Agent that doesn't support it. Key it by the Task.
 */
export function ContinueFresh({ taskId }: { taskId: number }) {
  const sessions = useLiveSessions().data?.list
  const session = sessions?.find((s) => s.task_id === taskId)
  const [wasWriting, setWasWriting] = useState(false)
  const press = useContinueFresh(taskId)
  const cancel = useCancelContinueFresh(taskId)
  if (session && wasWriting !== isWriting(session)) setWasWriting(isWriting(session))
  // Sessions that can't be listed say nothing of whether this one has ended.
  const view = sessions ? continueFreshView(session, wasWriting) : null
  if (view === null) return null
  const { button, outcome } = view
  const error = button && (press.error ?? cancel.error)
  return (
    <div className="continue-fresh">
      {button && (
        <div className="continue-fresh-row">
          <button
            type="button"
            className="quiet-button"
            data-busy={view.cancel || undefined}
            disabled={button.disabled || press.isPending}
            onClick={() => {
              cancel.reset()
              press.mutate()
            }}
          >
            <Icon name="note" />
            {button.label}
          </button>
          {view.cancel && (
            <button type="button" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              {cancel.isPending ? 'Cancelling…' : 'Cancel'}
            </button>
          )}
        </div>
      )}
      {error && <p role="alert">{error.message}</p>}
      {/* Always there, so that a screen reader is told of what comes to stand in it. */}
      <p role="status">
        {view.cancel && <span className="sr-only">{WRITING_LABEL}</span>}
        {outcome && !outcome.failed && outcome.text}
      </p>
      {outcome?.failed && !error && <p role="alert">{outcome.text}</p>}
      {button?.why && <p>{button.why}</p>}
    </div>
  )
}
