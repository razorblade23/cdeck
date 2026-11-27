import { ApiError, apiUpload } from '../api/client'

// Enough for the largest image on a slow mobile link.
const UPLOAD_TIMEOUT_MINUTES = 5

/**
 * Upload an image, to be pasted into the Session that the Terminal of this connection shows. The
 * server decides whether it takes it, and the error of a refusal or failure says why. An upload
 * that takes too long is given up, so that it can't hold up those after it for ever.
 */
export async function uploadImage(taskId: number, connection: string, file: File) {
  const query = new URLSearchParams({ connection, name: file.name })
  const timeout = AbortSignal.timeout(UPLOAD_TIMEOUT_MINUTES * 60 * 1000)
  try {
    await apiUpload(`/tasks/${taskId}/terminal/images?${query}`, file, timeout)
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (timeout.aborted) {
      const why = `the upload took longer than ${UPLOAD_TIMEOUT_MINUTES} minutes`
      throw new Error(why, { cause: error })
    }
    // What `fetch` rejects with says little by itself, such as "Failed to fetch".
    const detail = error instanceof Error ? ` (${error.message})` : ''
    throw new Error(`the upload failed${detail}`, { cause: error })
  }
}
