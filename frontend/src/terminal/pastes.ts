// xterm.js 6.0.0 leaves a text paste's default action alone, so the browser also puts the text in
// xterm.js's hidden textarea, and a suggestion tapped on Android's keyboard then sends it again.
// Remove this once a stable release that prevents the default is adopted.

/** What `takeFilePastes` reads of a paste event, which a `ClipboardEvent` has. */
export interface PasteEvent {
  clipboardData: { getData(format: string): string; files: ArrayLike<File> } | null
  preventDefault(): void
  stopPropagation(): void
}

/**
 * Handle a paste as it goes down to xterm.js. One with files and no text goes to `take`, and stops
 * here. A paste with text has its default action prevented, so the browser doesn't leave the text
 * in xterm.js's textarea, but goes on to xterm.js, which sends the text once.
 */
export function handlePaste(event: PasteEvent, take: (files: File[]) => void): void {
  const data = event.clipboardData
  if (!data) return
  if (data.getData('text/plain') !== '') {
    event.preventDefault()
    return
  }
  if (data.files.length === 0) return
  // xterm.js would paste the empty text.
  event.preventDefault()
  event.stopPropagation()
  take(Array.from(data.files))
}

/**
 * Give `take` the files of every paste in `element` that has files and no text, and keep the text
 * of the others out of xterm.js's textarea (see `handlePaste`). Returns a function that stops this.
 */
export function takeFilePastes(element: HTMLElement, take: (files: File[]) => void): () => void {
  const paste = (event: ClipboardEvent) => handlePaste(event, take)
  // As the event goes down, before it reaches xterm.js.
  element.addEventListener('paste', paste, true)
  return () => element.removeEventListener('paste', paste, true)
}
