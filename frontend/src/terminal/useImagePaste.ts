import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { uploadImage } from './images'
import type { ScreenHandle } from './TerminalScreen'

const MAX_IMAGE_MB = 30 // as the server's limit

/**
 * Send images into the Session that a Terminal's screen shows. `paste` uploads the files one after
 * another, those of a later call after those of an earlier one, so that their paths arrive in
 * order. `uploading` says whether any is still to be dealt with, and `failures` why each that
 * didn't arrive didn't, until `dismiss` or the next paste once all are dealt with.
 */
export function useImagePaste(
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

  const send = useCallback(
    async (file: File) => {
      if (isReadOnly.current) throw new Error('This Terminal is read-only.')
      const connection = screen.current?.liveConnection()
      if (!connection) throw new Error('This Terminal is not showing the Session live.')
      // Refused here too, as the server's refusal comes only once the whole file is sent.
      if (file.size > MAX_IMAGE_MB * 1024 * 1024) {
        throw new Error(`Images can be at most ${MAX_IMAGE_MB} MB.`)
      }
      await uploadImage(taskId, connection, file)
    },
    [screen, taskId],
  )

  function paste(files: File[]) {
    if (waiting.current === 0) setFailures([])
    for (const file of files) {
      setPending(++waiting.current)
      queue.current = queue.current
        .then(() => send(file))
        .catch((error: unknown) => {
          const why = error instanceof Error ? error.message : String(error)
          setFailures((earlier) => [...earlier, `Can’t paste ${file.name}: ${why}`])
        })
        .finally(() => setPending(--waiting.current))
    }
  }

  return { paste, uploading: pending > 0, failures, dismiss: () => setFailures([]) }
}
