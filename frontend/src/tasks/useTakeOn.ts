import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useEffectEvent, useState } from 'react'
import { apiGet, apiPost } from '../api/client'
import type { components } from '../api/schema'
import { useProjects } from '../projects/api'
import { SHEET_KEY, useAllWorkflows } from '../workflows/api'
import { useComments, useNotes, type Task } from './api'
import { intakeHolder, markTakeOn, readState, sameText, textKey } from './intake'

export type TakeOnSheet = components['schemas']['TakeOnSheetRead']
type Accepted = components['schemas']['TakeOnRead']
type TurnDown = components['schemas']['TurnDown']

/** What was done with the Task here, to say where its buttons were. */
export type Outcome = { message: string }

/**
 * Take on and Turn down of the Task in the panel (ADR-0082), with the text they are held to.
 *
 * `sheet` is what `GET .../take-on` answers, whose text the panel shows. It is read again when
 * what cdeck holds of the Task changes, as live updates bring it: not on every change, as for a
 * Linked Task it asks GitHub. A text other than the one you were shown leaves `state` `changed`,
 * with the buttons off, until you say you have read it (`readAgain`).
 */
export function useTakeOn(task: Task) {
  const queryClient = useQueryClient()
  const holder = intakeHolder(task)
  const inIntake = holder !== null
  const own = holder?.id === task.id
  const linked = task.issue_number !== null
  const notes = useNotes(task.id)
  const comments = useComments(task.id, inIntake ? task.issue_number : null)
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const workflows = useAllWorkflows(own)
  const said = comments.data?.comments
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
    said?.map((comment) => [comment.author, comment.text]),
    project && [project.tracks, project.triage_workflow],
    workflows.data?.map((workflow) => [workflow.id, workflow.usable]),
  ])
  const sheet = useQuery({
    // Not under the boards' key: the text is not moved under you by every change.
    queryKey: [SHEET_KEY, 'take-on', task.id, changes],
    queryFn: () => apiGet<TakeOnSheet>(`/tasks/${task.id}/take-on`),
    enabled:
      own &&
      notes.data !== undefined &&
      (!linked || !comments.isPending) &&
      project !== undefined &&
      !workflows.isPending,
    placeholderData: keepPreviousData,
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })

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

  // The Comments on screen may be older than those of the text: read them once more.
  const readCommentsAgain = useEffectEvent(() => {
    if (linked && loaded && !matches) void comments.refetch()
  })
  useEffect(() => readCommentsAgain(), [sheet.dataUpdatedAt])

  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const refetch = () => queryClient.invalidateQueries({ queryKey: ['board'] })

  const takeOn = useMutation({
    mutationFn: (vars: { approved: TakeOnSheet['approved']; triage: boolean }) =>
      apiPost<Accepted>(`/tasks/${task.id}/take-on`, vars),
    // The Task says from here on where it stands, by this answer until it is read again. The
    // reading is not waited for: the panel is to close at once.
    onSuccess: async (accepted) => {
      await markTakeOn(queryClient, task.id, accepted.take_on)
      void refetch()
    },
    // Refused: show what there is now.
    onError: () => {
      void comments.refetch()
      void sheet.refetch()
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
    onSuccess: async () => {
      await refetch()
      setOutcome({ message: 'Turned down. It is in Done as wontfix.' })
    },
  })

  return {
    holder,
    inIntake,
    own,
    approved,
    sheet: own ? sheet.data : undefined,
    state,
    /** Why the text to take the Task on by can't be read. */
    readError: own && !sheet.isFetching ? sheet.error : null,
    /** Turn down needs the text read, and no newer one waiting. */
    canTurnDown: textRead && (!own || !sheet.isPending) && state !== 'changed',
    /** You have read the new text, or ask for it where the screen is behind. */
    readAgain: () => {
      takeOn.reset()
      if (loaded && matches) return setSeen(key)
      void comments.refetch()
      void sheet.refetch()
    },
    /** Take the text now on screen as read, as after your own edit. */
    reread: () => setSeen(null),
    takeOn,
    turnDown,
    outcome,
  }
}

export type TakeOn = ReturnType<typeof useTakeOn>
