import { useState, type ReactNode } from 'react'
import {
  busyRefusal,
  launchFailed,
  useOpenSession,
  wipRefusal,
  type NowTask,
  type OpenSessionRequest,
  type SwapDestination,
} from './api'
import type { Opening } from './SessionControls'
import { StopAndContinueDialog } from './StopAndContinueDialog'
import { SwapDialog } from './SwapDialog'

type Swap = { swap_out_task_id: number; swap_destination: SwapDestination }
/** A refused request, waiting for the user to pick a Task to swap out. */
export type PendingSwap = { nowTasks: NowTask[]; retry: (swap: Swap) => void }
/**
 * A Start or Resume refused for a busy Project, waiting to hear whether to Stop the Session holding
 * it.
 */
type PendingStop = { holdingTitle: string; confirm: () => void }

/**
 * The Start and Resume flow of the board and of the Terminal: a full Now asks for a Swap, and a
 * busy Project whether to stop its Session and continue.
 *
 * `dialogs` is to be rendered, and asks those questions; `askForSwap` has it ask for a Swap on
 * behalf of another request too. `refusal` is why the last Start or Resume was otherwise refused,
 * with `onStartFresh` if that is to be offered. `onOpened` is called with the Task's id once its
 * Session is open, unless the caller has been unmounted meanwhile.
 */
export function useSessionOpening(onOpened: (taskId: number) => void): {
  opening: Opening
  askForSwap: (swap: PendingSwap) => void
  dialogs: ReactNode
  refusal: { error: Error; onStartFresh?: () => void } | null
} {
  const [pendingSwap, setPendingSwap] = useState<PendingSwap | null>(null)
  const [pendingStop, setPendingStop] = useState<PendingStop | null>(null)
  const session = useOpenSession()

  /** Each retry after a refusal keeps what the user chose for the ones before it. */
  function openSession(request: OpenSessionRequest) {
    session.mutate(request, {
      onSuccess: () => onOpened(request.taskId),
      onError: (error) => {
        const nowTasks = wipRefusal(error)
        if (nowTasks) {
          setPendingSwap({ nowTasks, retry: (swap) => openSession({ ...request, ...swap }) })
        }
        const holdingTitle = busyRefusal(error)
        if (holdingTitle !== null) {
          setPendingStop({
            holdingTitle,
            confirm: () => openSession({ ...request, stop_other_session: true }),
          })
        }
      },
    })
  }

  const opening: Opening = {
    pending: session.isPending ? session.variables : null,
    onOpenSession: (taskId, resume) => {
      // What an earlier refusal asked no longer stands: its holding Task may not hold any more.
      setPendingSwap(null)
      setPendingStop(null)
      openSession({ taskId, resume, stop_other_session: false })
    },
  }

  const refusal =
    session.isError && !wipRefusal(session.error) && busyRefusal(session.error) === null
      ? {
          error: session.error,
          // A conversation that can't be resumed, as once Claude has deleted it, leaves Start fresh.
          onStartFresh:
            session.variables.resume && launchFailed(session.error)
              ? () => opening.onOpenSession(session.variables.taskId, false)
              : undefined,
        }
      : null

  const dialogs = (
    <>
      {pendingSwap && (
        <SwapDialog
          nowTasks={pendingSwap.nowTasks}
          onCancel={() => setPendingSwap(null)}
          onConfirm={(swap) => {
            pendingSwap.retry(swap)
            setPendingSwap(null)
          }}
        />
      )}
      {pendingStop && (
        <StopAndContinueDialog
          holdingTitle={pendingStop.holdingTitle}
          onCancel={() => setPendingStop(null)}
          onConfirm={() => {
            pendingStop.confirm()
            setPendingStop(null)
          }}
        />
      )}
    </>
  )

  return { opening, askForSwap: setPendingSwap, dialogs, refusal }
}
