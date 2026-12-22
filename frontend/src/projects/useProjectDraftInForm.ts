import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { takeProjectDraft, useProjectDraftTarget } from '../workflows/overlays'
import type { Project } from './api'
import {
  listsChanged,
  openedLists,
  openQuestion,
  type FormLists,
  type ReadDraft,
} from './projectDraft'
import { readProjectDraft } from './projectDraftApi'

export type ProjectDraftInForm = ReturnType<typeof useProjectDraftInForm>

/**
 * The part a Project Draft has in Edit project's form: opening it into the three lists, and which
 * one they were opened from. A tapped Notification of the Draft opens it too.
 */
export function useProjectDraftInForm(
  project: Project | undefined,
  lists: FormLists,
  replace: (lists: FormLists) => void,
) {
  const [opened, setOpened] = useState<ReadDraft | null>(null)
  const [opening, setOpening] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  // What the form holds once the Draft has been read, which may be after you typed more.
  const latest = useRef(lists)
  useEffect(() => {
    latest.current = lists
  })
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  /** With `again` false, the Draft the lists are already opened from is left alone. */
  async function open({ again = true } = {}) {
    if (!project) return
    setOpening(true)
    setFailure(null)
    try {
      const read = await readProjectDraft(project.id)
      // Gone by now: there is only Edit project to show.
      if (!read || !mounted.current) return
      if (!again && read.draft.created_at === opened?.draft.created_at) return
      const question = openQuestion(project.name, {
        stale: read.summary?.stale ?? false,
        replaces: listsChanged(latest.current, project),
      })
      if (question && !window.confirm(question)) return
      replace(openedLists(read.draft, latest.current))
      setOpened(read)
    } catch (error) {
      setFailure(error instanceof Error ? error.message : String(error))
    } finally {
      setOpening(false)
    }
  }

  const target = useProjectDraftTarget()
  const openAsked = useEffectEvent(() => void open({ again: false }))
  const projectId = project?.id
  useEffect(() => {
    if (!target || target.projectId !== projectId || !takeProjectDraft(target)) return
    // After the effect, as opening changes state.
    queueMicrotask(openAsked)
  }, [target, projectId])

  return {
    opened,
    opening,
    failure,
    open: () => open(),
    /** The Draft was discarded: the lists keep what they hold. */
    forget: () => setOpened(null),
    /** The form was saved with the Draft of this `created_at` opened. */
    saved: (createdAt: string) =>
      setOpened((now) => (now?.draft.created_at === createdAt ? null : now)),
  }
}
