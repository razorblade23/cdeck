import { useState, type ReactNode } from 'react'
import { IconButton } from '../IconButton'
import {
  useCancelContinueFresh,
  useContinueFresh,
  useLiveSessions,
  useSendContinuationNote,
} from './api'
import { continueFreshView } from './continueFresh'
import { continueFreshBar } from './continueFreshBar'
import { useContinueFreshOffer } from './continueFreshOfferApi'

/**
 * Continue fresh in the bar of a Terminal or of the Focus view, for the Task shown: whether its
 * Context figure is amber (`full`), the `control` that goes beside that figure, and the `line`
 * that goes under the bar, saying how it went. What shows is decided by `continueFreshBar`, its
 * words and buttons by `continueFreshView`. The offer itself is an icon, named in its tooltip; what
 * goes on, and a Note to send again, are in words, to be read without holding anything.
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
  const { full, shown } = continueFreshBar(session, setting)
  // A bar says nothing of a Session that has ended, so what was being written doesn't matter.
  const view = shown ? continueFreshView(session, false) : null
  const button = view?.button ?? view?.send
  const asIcon = !!view?.button && !view.busy
  const pressing = view?.send ? send : press
  const error = view && pressedOn === taskId ? (press.error ?? cancel.error ?? send.error) : null
  const failure = error?.message ?? (view?.outcome?.failed ? view.outcome.text : null)
  // Nothing you have to act on, so only a screen reader is told.
  const news = view?.outcome && !view.outcome.failed ? view.outcome.text : null

  const control = view && button && (
    <span className="continue-fresh-offer" data-busy={view.busy || undefined}>
      <IconButton
        icon={asIcon ? 'note' : undefined}
        label={button.label}
        detail={button.why ?? (asIcon && full ? 'Context is getting full' : null)}
        disabled={button.disabled || pressing.isPending}
        onClick={() => {
          setPressedOn(taskId)
          cancel.reset()
          press.reset()
          send.reset()
          pressing.mutate()
        }}
      >
        {!asIcon && button.label}
      </IconButton>
      {view.cancel && (
        <button
          type="button"
          disabled={cancel.isPending}
          onClick={() => {
            setPressedOn(taskId)
            cancel.mutate()
          }}
        >
          {cancel.isPending ? 'Cancelling…' : 'Cancel'}
        </button>
      )}
    </span>
  )
  const line = (
    <div className={failure ? 'continue-fresh-line' : 'sr-only'}>
      {/* Always there, so that a screen reader is told of what comes to stand in it. */}
      <p role="status">
        <span className="sr-only">{view?.busy ? button?.label : news}</span>
      </p>
      {failure && <p role="alert">{failure}</p>}
    </div>
  )
  return { full, control, line }
}
