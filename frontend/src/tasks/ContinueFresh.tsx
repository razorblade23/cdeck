import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { Icon } from '../icons'
import {
  useCancelContinueFresh,
  useContinueFresh,
  useLiveSessions,
  useSendContinuationNote,
} from './api'
import { contextMark } from './contextMark'
import { continueFreshView, isUnderWay } from './continueFresh'
import { useContinueFreshOffer } from './continueFreshOfferApi'
import { useForgetEndedRefusals } from './continueFreshRefusals'

/**
 * Continue fresh for a Task with a live Session, in its panel: the button, with why it can't be
 * pressed or how the last one ended under it. While one is under way the button says what cdeck is
 * doing, with **Cancel** until the conversation is being cleared, and after a Note that didn't get through
 * it sends it again. The Session's Context use stands after the buttons, while it is known. An Agent
 * that doesn't support Continue fresh has that figure alone. Keyboard focus on Cancel moves to the
 * button beside it as Cancel goes. Key it by the Task.
 */
export function ContinueFresh({ taskId }: { taskId: number }) {
  const sessions = useLiveSessions().data?.list
  const session = sessions?.find((s) => s.task_id === taskId)
  const [wasUnderWay, setWasUnderWay] = useState(false)
  const press = useContinueFresh(taskId)
  const cancel = useCancelContinueFresh(taskId)
  const send = useSendContinuationNote(taskId)
  const offer = useContinueFreshOffer().data
  useForgetEndedRefusals(sessions, taskId, press, cancel, send)
  const keptFocus = useFocusFromCancel()
  if (session && wasUnderWay !== isUnderWay(session)) setWasUnderWay(isUnderWay(session))
  // Sessions that can't be listed say nothing of whether this one has ended.
  const view = sessions ? continueFreshView(session, wasUnderWay) : null
  const mark = contextMark(session, offer)
  const figure = mark && (
    <span className="continue-fresh-context" data-full={mark.full || undefined}>
      <span aria-hidden="true">{mark.text}</span>
      <span className="sr-only">
        {mark.spoken}
        {mark.full && ', Context is getting full'}
      </span>
    </span>
  )
  if (view === null) {
    return (
      figure && (
        <div className="continue-fresh">
          <div className="continue-fresh-row">{figure}</div>
        </div>
      )
    )
  }
  const { button, outcome } = view
  const action = button ?? view.send
  const error = action && (press.error ?? cancel.error ?? send.error)
  const pressing = view.send ? send : press
  // `aria-disabled`, not `disabled`, so that keyboard focus can rest on the button.
  const blocked = action?.disabled || pressing.isPending
  return (
    <div className="continue-fresh">
      {action && (
        <div className="continue-fresh-row">
          <button
            ref={keptFocus.main}
            type="button"
            className="quiet-button"
            data-busy={view.busy || undefined}
            aria-disabled={blocked || undefined}
            onClick={() => {
              if (blocked) return
              cancel.reset()
              press.reset()
              send.reset()
              pressing.mutate()
            }}
          >
            <Icon name="note" />
            {action.label}
          </button>
          {view.cancel && (
            <button
              ref={keptFocus.cancel}
              type="button"
              aria-disabled={cancel.isPending || undefined}
              onClick={() => {
                if (!cancel.isPending) cancel.mutate()
              }}
            >
              {cancel.isPending ? 'Cancelling…' : 'Cancel'}
            </button>
          )}
          {figure}
        </div>
      )}
      {error && <p role="alert">{error.message}</p>}
      {/* Always there, so that a screen reader is told of what comes to stand in it. */}
      <p role="status">
        {view.busy && <span className="sr-only">{button?.label}</span>}
        {outcome && !outcome.failed && outcome.text}
      </p>
      {outcome?.failed && !error && <p role="alert">{outcome.text}</p>}
      {action?.why && <p>{action.why}</p>}
    </div>
  )
}

/** Gives `main` the keyboard focus where `cancel` has it as it is taken out of the page. */
function useFocusFromCancel() {
  const main = useRef<HTMLButtonElement>(null)
  const lost = useRef(false)
  // Its clean-up runs while Cancel is still in the page, and so still has the focus. It must stay
  // the same function, or each drawing would run it.
  const cancel = useCallback((element: HTMLButtonElement) => {
    return () => {
      if (element.contains(document.activeElement)) lost.current = true
    }
  }, [])
  useLayoutEffect(() => {
    if (!lost.current) return
    lost.current = false
    main.current?.focus({ preventScroll: true })
  })
  return { main, cancel }
}
