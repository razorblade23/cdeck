import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { apiGet, apiPost } from '../api/client'
import type { components } from '../api/schema'
import { useProjects } from '../projects/api'
import { SHEET_KEY, useAllWorkflows } from '../workflows/api'
import { useComments, useNotes, type Comments, type Task } from './api'
import { saveTask } from './savedAnswers'
import { intakeHolder, markTakeOn, readState, sameText, textKey } from './intake'
import { keptTextQueries, readsAgainByCheck, uncheckedLine } from './keptText'
import { commentsComeWithText, commentsOfTakeOn, issueNotOpen } from './takeOnComments'

export type TakeOnSheet = components['schemas']['TakeOnSheetRead']
type Accepted = components['schemas']['TakeOnRead']
type TurnDown = components['schemas']['TurnDown']

/** What was done with the Task here, to say where its buttons were. */
export type Outcome = { message: string }

/**
 * Take on and Turn down of the Task in the panel (ADR-0082), with the text they are held to.
 *
 * `sheet` is what `GET .../take-on` answers, whose text the panel shows, its Comments included
 * (`comments`). It is read again when what cdeck holds of the Task changes, as live updates bring
 * it: not on every change, as for a Linked Task it asks GitHub. A text other than the one you were
 * shown leaves `state` `changed`, with the buttons off, until you say you have read it
 * (`readAgain`). Text cdeck kept is usable at once and checked against GitHub behind it
 * (`keptText`).
 */
export function useTakeOn(task: Task) {
  const queryClient = useQueryClient()
  const holder = intakeHolder(task)
  const inIntake = holder !== null
  const own = holder?.id === task.id
  const linked = task.issue_number !== null
  const notes = useNotes(task.id)
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const workflows = useAllWorkflows(own)
  const changes = JSON.stringify([
    task.title,
    task.body,
    task.updated_at,
    task.kind,
    task.effort,
    task.areas,
    task.track,
    task.blocked_by,
    task.children,
    // A Take on that failed may have failed on a text newer than the one read.
    task.take_on?.state === 'not_taken_on' && task.take_on.reason,
    notes.data?.map((note) => [note.author, note.text, note.category, note.superseded]),
    project && [project.tracks, project.triage_workflow],
    workflows.data?.map((workflow) => [workflow.id, workflow.usable]),
  ])
  const queries = keptTextQueries<TakeOnSheet>({
    client: queryClient,
    // Not under the boards' key: the text is not moved under you by every change.
    key: [SHEET_KEY, 'take-on', task.id, changes],
    taskId: task.id,
    get: apiGet<TakeOnSheet>,
  })
  const sheet = useQuery({
    ...queries.sheet,
    enabled:
      own &&
      !notes.isPending &&
      project !== undefined &&
      !workflows.isPending,
    placeholderData: keepPreviousData,
  })
  const check = useQuery(queries.check(sheet))

  // The Comments of a Linked Task that can be taken on come with its text, from one reading.
  const [notOpen, setNotOpen] = useState(false)
  const closed = issueNotOpen(notOpen, sheet)
  if (closed !== notOpen) setNotOpen(closed)
  const fromSheet = commentsComeWithText({ own, linked, notOpen: closed })
  const read = own ? sheet.data?.comments : undefined
  const [lastRead, setLastRead] = useState<Comments>()
  if (read && read !== lastRead) setLastRead(read)
  const alone = useComments(task.id, inIntake && !fromSheet ? task.issue_number : null, lastRead)
  const comments = fromSheet ? commentsOfTakeOn(sheet, read, lastRead) : alone
  const said = comments.data?.comments

  const approved = own ? sheet.data?.approved : undefined
  // Whether what is read is what there is now, and not on its way.
  const settled = !sheet.isFetching && !sheet.isPlaceholderData && !comments.isFetching
  const textRead = notes.data !== undefined && (!linked || said !== undefined)
  const matches = approved !== undefined && sameText(approved, linked ? said : undefined, notes.data)
  const key = approved ? textKey(approved) : null
  const [seen, setSeen] = useState<string | null>(null)
  const loaded = textRead && approved !== undefined && settled && !sheet.isError
  if (loaded && matches && seen === null) setSeen(key)
  const state = readState({ loaded, matches, key, seen })

  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const refetch = () => queryClient.invalidateQueries({ queryKey: ['board'] })
  /** The text and the Comments once more, each from where it is read. */
  const readGitHubAgain = () => {
    if (inIntake && linked && !fromSheet) void alone.refetch()
    // Kept text not yet checked stays usable meanwhile.
    void (readsAgainByCheck(sheet) ? check.refetch() : sheet.refetch())
  }

  const takeOn = useMutation({
    mutationFn: (vars: { approved: TakeOnSheet['approved']; triage: boolean }) =>
      apiPost<Accepted>(`/tasks/${task.id}/take-on`, vars),
    // The Task says from here on where it stands, by this answer until it is read again. That
    // reading is not waited for: the panel is to close at once.
    onSuccess: (accepted) => markTakeOn(queryClient, task.id, accepted.take_on),
    // Refused: show what there is now.
    onError: () => {
      readGitHubAgain()
      void refetch()
    },
  })

  const turnDown = useMutation({
    mutationFn: (answers: { finish_children?: 'wontfix'; runs_answered?: number[] }) => {
      const body: TurnDown = {
        children: answers.finish_children,
        runs_answered: answers.runs_answered,
      }
      return apiPost<Task>(`/tasks/${task.id}/turn-down`, body)
    },
    onSuccess: async (turnedDown) => {
      await saveTask(queryClient, turnedDown)
      setOutcome({ message: 'Turned down. It is in Done as wontfix.' })
    },
  })

  return {
    holder,
    inIntake,
    own,
    approved,
    /**
     * The Comments for the timeline of a Linked Task that can be taken on, whose refetch reads the
     * text again too; else the timeline reads its own.
     */
    comments: own && linked
      ? {
          data: comments.data,
          error: comments.error,
          isFetching: comments.isFetching,
          refetch: readGitHubAgain,
        }
      : undefined,
    /** The last Comments that came with the text, shown while the timeline reads its own. */
    commentsBefore: lastRead,
    sheet: own ? sheet.data : undefined,
    state,
    /** That kept text could not be checked against GitHub. */
    unchecked: own ? uncheckedLine(sheet, check) : null,
    /** Why the text to take the Task on by can't be read. */
    readError: own && !sheet.isFetching ? sheet.error : null,
    /** Turn down needs the text read, and no newer one waiting. */
    canTurnDown: textRead && (!own || !sheet.isPending) && state !== 'changed',
    /** You have read the new text, or ask for it where the screen is behind. */
    readAgain: () => {
      takeOn.reset()
      if (loaded && matches) return setSeen(key)
      readGitHubAgain()
    },
    /** Take the text now on screen as read, as after your own edit. */
    reread: () => setSeen(null),
    takeOn,
    turnDown,
    outcome,
  }
}

export type TakeOn = ReturnType<typeof useTakeOn>
