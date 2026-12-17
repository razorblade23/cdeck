// What the Terminal and the form for a new Task share about files to be uploaded. It imports
// nothing, so that node's test runner can load it.

const MB = 1024 * 1024
const MAX_FILE_MB = 30 // as the server's limit

/** Why a file of this many bytes is not to be uploaded; null if it may be. */
export function sizeRefusal(size: number): string | null {
  return size > MAX_FILE_MB * MB ? `Files can be at most ${MAX_FILE_MB} MB.` : null
}

/** The files small enough to upload, in order, and why each of the others is not among them. */
export function withinSize(files: File[]): { taken: File[]; refusals: string[] } {
  const taken: File[] = []
  const refusals: string[] = []
  for (const file of files) {
    const refusal = sizeRefusal(file.size)
    if (refusal === null) taken.push(file)
    else refusals.push(`Can’t attach ${file.name}: ${refusal}`)
  }
  return { taken, refusals }
}

/** A file's size in words, in the units of its limit: `0 bytes`, `12 KB`, `3.4 MB`. */
export function sizeText(size: number): string {
  if (size < 1024) return size === 1 ? '1 byte' : `${size} bytes`
  // Rounded up, so that no file seems to be empty. A whole MB is said as one.
  const kilobytes = Math.ceil(size / 1024)
  if (kilobytes < 1024) return `${kilobytes} KB`
  return `${Number((size / MB).toFixed(1))} MB`
}

/** A file that didn't arrive, and why. */
export type FailedUpload = { file: File; why: string }

/**
 * Upload the files one after another, in order. One that fails doesn't stop the rest. Gives those
 * that failed, which are all there is to try again.
 */
export async function uploadInOrder(
  files: File[],
  upload: (file: File) => Promise<void>,
): Promise<FailedUpload[]> {
  const failed: FailedUpload[] = []
  for (const file of files) {
    try {
      await upload(file)
    } catch (error) {
      failed.push({ file, why: error instanceof Error ? error.message : String(error) })
    }
  }
  return failed
}
