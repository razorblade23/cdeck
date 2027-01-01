import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { IconButton } from '../IconButton'
import {
  useCancelContinueFresh,
  useContinueFresh,
  useLiveSessions,
  useSendContinuationNote,
} from './api'
import { continueFreshView } from './continueFresh'
import { continueFreshBar, continueFreshIcon, isSecondTap } from './continueFreshBar'
import { useContinueFreshOffer } from './continueFreshOfferApi'
import { useForgetEndedRefusals } from './continueFreshRefusals'

/**
 * Continue fresh in the bar of a Terminal or of the Focus view, for the Task shown: whether its
 * Context figure is amber (`full`), the `control` for the bar, and the `line` that goes under it.
 * What shows is decided by `continueFreshBar`, its words by `continueFreshView` and its icon by
 * `continueFreshIcon`. The bar has one icon, named in its tooltip, so that it stays one line; what
 * goes on, how it failed and a Note to send again are in words in the line, to be read without
 * holding anything.
 */
export function useContinueFreshBar(taskId: number | undefined): {
  full: boolean
  control: ReactNode
  line: ReactNode
} {
  const sessions = useLiveSessions().data?.list
  const session = sessions?.find((s) => s.task_id === taskId)
  const setting = useContinueFreshOffer().data
  // Never pressed without a Task, as there is then no button.
  const press = useContinueFresh(taskId ?? 0)
  const cancel = useCancelContinueFresh(taskId ?? 0)
  const send = useSendContinuationNote(taskId ?? 0)
  // A refusal belongs to the Task it was pressed on, which the Focus view can switch from.
  const [pressedOn, setPressedOn] = useState<number>()
  useForgetEndedRefusals(sessions, pressedOn, press, cancel, send)
  const { full, shown } = continueFreshBar(session, setting)
  // A bar says nothing of a Session that has ended, so what was being written doesn't matter.
  const view = shown ? continueFreshView(session, false) : null
  const icon =
    view &&
    continueFreshIcon(view, { full, pressing: press.isPending, cancelling: cancel.isPending })
  const error = view && pressedOn === taskId ? (press.error ?? cancel.error ?? send.error) : null
  const failure = error?.message ?? (view?.outcome?.failed ? view.outcome.text : null)
  const status = view?.busy ? view.button?.label : null
  // Nothing you have to act on, so only a screen reader is told.
  const news = view?.outcome && !view.outcome.failed ? view.outcome.text : null
  const keptFocus = useKeptFocus(taskId)
  const takenAt = useRef<number>(undefined)

  function take(act: 'continue' | 'cancel' | 'send') {
    const now = performance.now()
    if (isSecondTap(takenAt.current, now)) return
    takenAt.current = now
    setPressedOn(taskId)
    // A Cancel leaves what the press before it on the same Task was refused for.
    if (act === 'cancel') {
      if (pressedOn !== taskId) press.reset()
      return cancel.mutate()
    }
    cancel.reset()
    press.reset()
    send.reset()
    if (act === 'send') send.mutate()
    else press.mutate()
  }

  const control = icon && (
    <span ref={keptFocus} className="continue-fresh-offer">
      <IconButton
        icon={icon.icon}
        label={icon.label}
        detail={icon.detail}
        disabled={icon.disabled}
        onClick={() => {
          if (icon.press) take(icon.press)
        }}
      />
    </span>
  )
  const line = (
    <div className={failure || status || view?.send ? 'continue-fresh-line' : 'sr-only'}>
      {/* Always there, so that a screen reader is told of what comes to stand in it. */}
      <p role="status">{status ?? <span className="sr-only">{news}</span>}</p>
      {failure && <p role="alert">{failure}</p>}
      {view?.send && (
        <span ref={keptFocus}>
          <IconButton
            label={view.send.label}
            detail={view.send.why}
            disabled={view.send.disabled || send.isPending}
            onClick={() => take('send')}
          >
            {view.send.label}
          </IconButton>
        </span>
      )}
    </div>
  )
  return { full, control, line }
}

/**
 * Keeps the focus on Continue fresh as the control that has it goes: give the returned ref to what
 * holds the bar's icon and what holds the line's button, of which one is there at a time. The one
 * there next takes the focus, if the same Task is still shown; so does the icon where it is drawn
 * anew, as when the layout changes.
 */
function useKeptFocus(taskId: number | undefined) {
  const holder = useRef<HTMLElement>(null)
  const lostOn = useRef<number>(undefined)
  // Its clean-up runs while the control is still in the page, and so still has the focus.
  const ref = useCallback(
    (element: HTMLSpanElement) => {
      holder.current = element
      return () => {
        if (element.contains(document.activeElement)) lostOn.current = taskId
        if (holder.current === element) holder.current = null
      }
    },
    [taskId],
  )
  // Not in the clean-up itself, where React tells of no focus and the tooltip wouldn't show.
  useLayoutEffect(() => {
    const lost = lostOn.current
    lostOn.current = undefined
    if (lost === undefined || lost !== taskId) return
    holder.current?.querySelector<HTMLElement>('.icon-button')?.focus({ preventScroll: true })
  })
  return ref
}
