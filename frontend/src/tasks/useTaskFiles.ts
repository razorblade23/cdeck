import { useLayoutEffect, useRef, useState } from 'react'
import { withinSize, type FailedUpload } from '../uploads/files'
import { useFilePicker } from '../uploads/useFilePicker'
import { useLeaveGuard } from '../workflows/useLeaveGuard'
import { useAttachFiles, type FileTarget } from './api'

/** A file chosen in a form. The same one can be chosen twice, so each choice has its own id. */
type Chosen = { id: number; file: File }

/**
 * Where a form is: `writing` until its Task or Note is made or saved, then `uploading` the files, one
 * after another, and `failed` if any didn't arrive. From there on it never goes back.
 */
type Phase =
  | { at: 'writing' }
  | { at: 'uploading' }
  | { at: 'failed'; target: FileTarget; failed: FailedUpload[] }

/**
 * What the forms for a Task and for a Note share about the files attached in them: choosing and
 * removing them, uploading them, retrying those that failed, and asking before they are left
 * behind. `pending` is whether the Task or Note is being made or saved, `onDone` closes the form,
 * and `into` is what the files are added to. The form renders
 * `ChosenFiles`, `UploadOutcome`, `FileButton`, `picker.input` and, once it has failed,
 * `FailedActions`.
 */
export function useTaskFiles(
  pending: boolean,
  onDone: () => void,
  into: 'Task' | 'Note' = 'Task',
) {
  const attach = useAttachFiles()
  const [chosen, setChosen] = useState<Chosen[]>([])
  const [refusals, setRefusals] = useState<string[]>([]) // of the files chosen last
  const [phase, setPhase] = useState<Phase>({ at: 'writing' })
  const nextId = useRef(0)
  // The files now listed: they can change while a question, such as a Swap, holds up the Task.
  const listed = useRef(chosen)
  useLayoutEffect(() => {
    listed.current = chosen
  }, [chosen])
  const form = useRef<HTMLFormElement>(null)
  const fileButton = useRef<HTMLButtonElement>(null)
  const status = useRef<HTMLParagraphElement>(null)
  const tryAgain = useRef<HTMLButtonElement>(null)

  const picker = useFilePicker((files) => {
    const { taken, refusals } = withinSize(files)
    setRefusals(refusals)
    setChosen((earlier) => [...earlier, ...taken.map((file) => ({ id: nextId.current++, file }))])
  })

  const sending = pending || phase.at === 'uploading'
  useLeaveGuard(
    phase.at === 'failed' || (sending && chosen.length > 0),
    phase.at === 'failed'
      ? `Leave without the files that were not added to the ${into}?`
      : `Files are still being added to the ${into}. Leave, and perhaps lose them?`,
  )

  // The control in use goes as the actions change. Focus elsewhere on the page is left there.
  useLayoutEffect(() => {
    const next = phase.at === 'uploading' ? status.current : tryAgain.current
    const focused = document.activeElement
    if (!focused || focused === document.body || form.current?.contains(focused)) next?.focus()
  }, [phase.at])

  async function upload(target: FileTarget, files: File[]) {
    setPhase({ at: 'uploading' })
    const failed = await attach(target, files)
    if (failed.length === 0) {
      onDone()
      return
    }
    setPhase({ at: 'failed', target, failed })
  }

  /** Upload the listed files to the target, which closes the form if there are none. */
  function uploadTo(target: FileTarget) {
    const files = listed.current.map(({ file }) => file)
    if (files.length === 0) onDone()
    else void upload(target, files)
  }

  function retry(target: FileTarget, failed: FailedUpload[]) {
    // Only these are still listed.
    setChosen(failed.map(({ file }) => ({ id: nextId.current++, file })))
    void upload(target, failed.map(({ file }) => file))
  }

  function remove(index: number) {
    // Before its button goes: to the next file's, or else the one before, or else File.
    const buttons = form.current?.querySelectorAll<HTMLElement>('.chosen-files button')
    const next = buttons?.[index + 1] ?? buttons?.[index - 1] ?? fileButton.current
    next?.focus()
    setChosen((files) => files.filter((_, at) => at !== index))
  }

  return {
    into,
    chosen,
    refusals,
    clearRefusals: () => setRefusals([]),
    phase,
    sending,
    picker,
    uploadTo,
    retry,
    remove,
    onDone,
    form,
    fileButton,
    status,
    tryAgain,
  }
}

export type TaskFiles = ReturnType<typeof useTaskFiles>
