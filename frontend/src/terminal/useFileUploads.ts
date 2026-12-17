import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import type { ScreenHandle } from './TerminalScreen'
import { sizeRefusal } from '../uploads/files'
import { uploadFile } from '../uploads/uploadFile'

/**
 * Send files into the Session that a Terminal's screen shows. `send` uploads the files one after
 * another, those of a later call after those of an earlier one, so that their paths arrive in
 * order. `uploading` says whether any is still to be dealt with, and `failures` why each that
 * didn't arrive didn't, until `dismiss` or the next paste once all are dealt with.
 */
export function useFileUploads(
  screen: RefObject<ScreenHandle | null>,
  taskId: number,
  readOnly: boolean,
) {
  const [pending, setPending] = useState(0)
  const [failures, setFailures] = useState<string[]>([])
  const queue = useRef(Promise.resolve())
  const waiting = useRef(0) // as `pending`, but known at once
  // Read as each upload begins, which may be long after the paste.
  const isReadOnly = useRef(readOnly)
  useLayoutEffect(() => {
    isReadOnly.current = readOnly
  })

  const sendOne = useCallback(
    async (file: File) => {
      if (isReadOnly.current) throw new Error('This Terminal is read-only.')
      const connection = screen.current?.liveConnection()
      if (!connection) throw new Error('This Terminal is not showing the Session live.')
      // Refused here too, as the server's refusal comes only once the whole file is sent.
      const tooLarge = sizeRefusal(file.size)
      if (tooLarge) throw new Error(tooLarge)
      await uploadFile(`/tasks/${taskId}/terminal/files`, file, { connection })
    },
    [screen, taskId],
  )

  function send(files: File[]) {
    if (waiting.current === 0) setFailures([])
    for (const file of files) {
      setPending(++waiting.current)
      queue.current = queue.current
        .then(() => sendOne(file))
        .catch((error: unknown) => {
          const why = error instanceof Error ? error.message : String(error)
          setFailures((earlier) => [...earlier, `Can’t paste ${file.name}: ${why}`])
        })
        .finally(() => setPending(--waiting.current))
    }
  }

  return { send, uploading: pending > 0, failures, dismiss: () => setFailures([]) }
}
