import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useAgents } from '../agents/api'
import { useStarterSkills } from '../settings/api'
import { CLAUDE_CODE_KEY, offeredSkills } from '../settings/starterSkills'
import {
  busyRefusal,
  launchFailed,
  useOpenSession,
  type ChildrenOpen,
  type HoldingTask,
  type NowTask,
  type OpenSessionRequest,
  type Task,
} from './api'
import { BlockedStartDialog } from './BlockedStartDialog'
import { FinishChildrenDialog } from './FinishChildrenDialog'
import { openBlockers } from './blockers'
import type { QueuedRun } from './queuedRuns'
import { namedTask } from './taskNumber'
import { isAskedRefusal, refusalQuestion, type Answer } from './refusals'
import { RunsDialog } from './RunsDialog'
import type { Opening } from './SessionControls'
import {
  newSessionRequest,
  sessionRequest,
  withAnswer,
  withStarterSkill,
  withStop,
  type Swap,
} from './sessionRequest'
import { StarterSkillDialog } from './StarterSkillDialog'
import { StopAndContinueDialog } from './StopAndContinueDialog'
import { SwapDialog } from './SwapDialog'

/** A refused request, waiting for the user to pick a Task to swap out. */
export type PendingSwap = { nowTasks: NowTask[]; retry: (swap: Swap) => void }
/**
 * A request that would send a Parent Task to Done, refused for its open Child Tasks, waiting to
 * hear whether to finish them as `wontfix`; `confirm` repeats the request with that answer.
 */
export type PendingChildren = { refusal: ChildrenOpen; confirm: () => void }
/**
 * A move to Done that would start or Cancel Queued Runs, refused until you answer; `confirm`
 * repeats the request with them in `runs_answered`. `act` is what its button begins with.
 */
type PendingRuns = { runs: QueuedRun[]; act: string; confirm: () => void }
/**
 * What a request refused for a full Now, for open Child Tasks or for Queued Runs is repeated with,
 * on top of the answers given before.
 */
export type Retry = Answer
/** Asks about a refusal that has a question, and repeats the request with the answer. */
export type Refusal = (error: unknown, retry: (more: Retry) => void) => void

/**
 * A Start or Resume refused for a busy Project, waiting to hear whether to Stop the Sessions
 * holding it.
 */
type PendingStop = { holdingTasks: HoldingTask[]; confirm: () => void }
/** A Start on a Blocked Task, waiting to hear whether to go on. */
type PendingBlocked = {
  title: string
  blockers: { id: number; number: number; title: string }[]
  claim: Task['claim']
  confirm: () => void
}
/**
 * A Start waiting to hear which of these Starter skills, if any, is to open it. `turn` tells one
 * asking from the next.
 */
type PendingChoice = { skills: string[]; request: OpenSessionRequest; turn: number }

/**
 * The Start, Resume and New session flow of every page: a Start in a Project with Starter skills
 * first asks which to use, if any; a New session offers none, as a skill is itself a prompt. Then a
 * full Now asks for a Swap, and a busy Project whether to stop its Sessions and continue.
 *
 * `dialogs` is to be rendered, and asks those questions. `handleRefusal` has it ask on behalf of
 * another request too, as the Swap for a full Now, the question about open Child Tasks or the one
 * about the Queued Runs a move to Done starts or Cancels, and repeat that request with the answer
 * through `retry`; it gives up a Start still to be asked about
 * its skill, and what was waiting to hear whether to stop Sessions and continue. `isAsked` says
 * whether an error is one of those, which is then no error to show.
 * `refusal` is why the last Start or Resume was otherwise refused, with the Task it was for, or null
 * for a New session, and `onStartFresh` if that is to be offered. `onOpened` is called with the Task's id once its
 * Session is open, unless the caller has been unmounted meanwhile.
 */
export function useSessionOpening(onOpened?: (taskId: number) => void): {
  opening: Opening
  handleRefusal: (error: unknown, retry: (more: Retry) => void) => void
  isAsked: (error: unknown) => boolean
  dialogs: ReactNode
  refusal: {
    taskId: number | null
    error: Error
    onStartFresh?: (model: string | null) => void
  } | null
} {
  const [pendingSwap, setPendingSwap] = useState<PendingSwap | null>(null)
  const [pendingStop, setPendingStop] = useState<PendingStop | null>(null)
  const [pendingChoice, setPendingChoice] = useState<PendingChoice | null>(null)
  const [pendingChildren, setPendingChildren] = useState<PendingChildren | null>(null)
  const [pendingRuns, setPendingRuns] = useState<PendingRuns | null>(null)
  const [pendingBlocked, setPendingBlocked] = useState<PendingBlocked | null>(null)
  // A Start that came before the Starter skills had been read, waiting for them.
  const [reading, setReading] = useState<OpenSessionRequest | null>(null)
  // Why that read failed, and for which Task.
  const [unread, setUnread] = useState<{ taskId: number | null; error: Error | null } | null>(null)
  // Counts what has been asked for here, so that a Start that waited, for a read or a refusal, can
  // tell whether it still is.
  const asked = useRef(0)
  // The Task the last Start or Resume was asked for, as it stood: what a Start fresh warns about.
  const lastTask = useRef<Parameters<Opening['onOpenSession']>[0] | null>(null)
  // Nothing is, once the caller has been unmounted.
  useEffect(() => () => void asked.current++, [])
  const starterSkills = useStarterSkills()
  const agents = useAgents()
  const session = useOpenSession()

  /** Each retry after a refusal keeps what the user chose for the ones before it, model included. */
  function openSession(request: OpenSessionRequest) {
    const turn = asked.current
    session.mutate(request, {
      onSuccess: (task) => onOpened?.(task.id),
      onError: (error) => {
        handleRefusal(error, (more) => openSession(withAnswer(request, more)))
        const holdingTasks = busyRefusal(error)
        // Not if something has been asked for since, such as a Swap by `askForSwap`.
        if (holdingTasks && turn === asked.current) {
          setPendingStop({
            holdingTasks,
            confirm: () => openSession(withStop(request, holdingTasks.map((task) => task.id))),
          })
        }
      },
    })
  }

  /**
   * Start, asking first which Starter skill to use if the Task's Project has any: those saved by
   * cdeck, so that Claude Code is not asked. If they have to be read first, nothing comes of it
   * once something else has been asked for, or the caller has been unmounted.
   */
  async function start(request: OpenSessionRequest) {
    const turn = asked.current
    let saved = starterSkills.data
    if (!saved) {
      setReading(request)
      const read = await starterSkills.refetch()
      if (turn !== asked.current) return
      setReading(null)
      if (!read.data) {
        setUnread({ taskId: request.taskId, error: read.error })
        return
      }
      saved = read.data
    }
    // Those of the Agent the Start opens: the one chosen, else the default Agent.
    const agent = request.agent ?? agents.data?.default ?? CLAUDE_CODE_KEY
    const skills = offeredSkills(saved, agent, request.projectId)
    if (skills.length === 0) openSession(request)
    else setPendingChoice({ skills, request, turn })
  }

  /** Give up a Start that has not been sent: one still reading, or asking for its skill. */
  function abandonStart() {
    asked.current++
    setReading(null)
    setPendingChoice(null)
    setPendingBlocked(null)
  }

  /**
   * Asks about a full Now, open Child Tasks or Queued Runs, if that is why `error` is one; `retry`
   * repeats it with the answer.
   */
  function handleRefusal(error: unknown, retry: (more: Retry) => void) {
    const question = refusalQuestion(error, retry)
    if (!question) return
    // So that one question is asked at a time.
    abandonStart()
    clearQuestions()
    if (question.kind === 'swap') {
      setPendingSwap({ nowTasks: question.nowTasks, retry: question.answer })
    } else if (question.kind === 'children') {
      setPendingChildren({ refusal: question.refusal, confirm: question.answer })
    } else setPendingRuns({ runs: question.runs, act: question.act, confirm: question.answer })
  }

  const isAsked = isAskedRefusal

  /** Gives up what was being asked, as the questions after a refusal and Stop and continue. */
  function clearQuestions() {
    setPendingSwap(null)
    setPendingStop(null)
    setPendingChildren(null)
    setPendingRuns(null)
  }

  const opening: Opening = {
    pending: session.isPending ? session.variables : reading,
    onNewSession: (projectId, model, agent) => {
      abandonStart()
      clearQuestions()
      setUnread(null)
      // Each retry after a question sends this same request, which makes its Task afresh.
      openSession(newSessionRequest(projectId, model, agent))
    },
    onOpenSession: (task, resume, model, agent) => {
      // What was asked before no longer stands: a holding Task, say, may not hold any more.
      abandonStart()
      clearQuestions()
      setUnread(null)
      lastTask.current = task
      const request = sessionRequest(task, resume, model, agent)
      const blockers = openBlockers({ blocked_by: task.blocked_by ?? [] })
      if (resume) openSession(request)
      else if (blockers.length > 0 || task.claim) {
        // A warning only: going on is the Start as it was asked for.
        setPendingBlocked({
          title: task.title ?? namedTask(task.number),
          blockers,
          claim: task.claim ?? null,
          confirm: () => void start(request),
        })
      } else void start(request)
    },
  }

  // A conversation that can't be resumed, as once Claude has deleted it, leaves Start fresh.
  const unresumed =
    session.isError && session.variables.resume && launchFailed(session.error)
      ? session.variables
      : null
  const startFresh = unresumed
    ? (model: string | null) => {
        const { taskId, projectId } = unresumed
        if (taskId === null) return
        const earlier = lastTask.current?.id === taskId ? lastTask.current : null
        // With what the Resume was asked for, so that a Blocked or Claimed Task warns as at Start.
        opening.onOpenSession(earlier ?? { id: taskId, project_id: projectId }, false, model)
      }
    : undefined
  // A failed read of the Starter skills takes the place of an earlier refusal, and keeps the Start
  // fresh that one offered for the same Task.
  const refusal = unread
    ? {
        taskId: unread.taskId,
        error: new Error(
          // A read can end with neither the skills nor an error, if something cancels it.
          `Could not read the Starter skills${unread.error ? `: ${unread.error.message}` : '.'}`,
        ),
        onStartFresh: unread.taskId === unresumed?.taskId ? startFresh : undefined,
      }
    : session.isError && !isAsked(session.error) && !busyRefusal(session.error)
      ? { taskId: session.variables.taskId, error: session.error, onStartFresh: startFresh }
      : null

  const dialogs = (
    <>
      {pendingChoice && (
        <StarterSkillDialog
          key={pendingChoice.turn} // each asking anew, with Cancel focused
          skills={pendingChoice.skills}
          onCancel={() => setPendingChoice(null)}
          onChoose={(skill) => {
            openSession(withStarterSkill(pendingChoice.request, skill))
            setPendingChoice(null)
          }}
        />
      )}
      {pendingBlocked && (
        <BlockedStartDialog
          title={pendingBlocked.title}
          blockers={pendingBlocked.blockers}
          claim={pendingBlocked.claim}
          onCancel={() => setPendingBlocked(null)}
          onConfirm={() => {
            pendingBlocked.confirm()
            setPendingBlocked(null)
          }}
        />
      )}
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
      {pendingChildren && (
        <FinishChildrenDialog
          refusal={pendingChildren.refusal}
          onCancel={() => setPendingChildren(null)}
          onConfirm={() => {
            pendingChildren.confirm()
            setPendingChildren(null)
          }}
        />
      )}
      {pendingRuns && (
        <RunsDialog
          // A new list is a new question: its focus starts afresh.
          key={pendingRuns.runs.map((r) => r.id).join(',')}
          runs={pendingRuns.runs}
          act={pendingRuns.act}
          onKeep={() => setPendingRuns(null)}
          onConfirm={() => {
            pendingRuns.confirm()
            setPendingRuns(null)
          }}
        />
      )}
      {pendingStop && (
        <StopAndContinueDialog
          holdingTasks={pendingStop.holdingTasks}
          onCancel={() => setPendingStop(null)}
          onConfirm={() => {
            pendingStop.confirm()
            setPendingStop(null)
          }}
        />
      )}
    </>
  )

  return { opening, handleRefusal, isAsked, dialogs, refusal }
}
