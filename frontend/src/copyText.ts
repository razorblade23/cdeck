export type CopyOutcome = 'copied' | 'failed'

/**
 * Put `text` on the clipboard. `shown` is the element that shows it, if one does: it is left
 * selected, for the user to copy by hand should this fail. Call it straight from the press, as a
 * browser allows the older copy command only then.
 */
export async function copyText(text: string, shown?: Element | null): Promise<CopyOutcome> {
  if (shown) window.getSelection()?.selectAllChildren(shown)
  // Only a secure context (https or localhost) has navigator.clipboard. Over plain http, as on
  // a Tailscale address, the older copy command still works, which copies what is selected.
  if (!window.isSecureContext) {
    return (shown ? copySelection() : copyUnseen(text)) ? 'copied' : 'failed'
  }
  try {
    await navigator.clipboard.writeText(text)
    return 'copied'
  } catch {
    return 'failed'
  }
}

function copySelection(): boolean {
  try {
    return document.execCommand('copy')
  } catch {
    return false
  }
}

/** Copies text that no element shows, from one that is there for only as long as that takes. */
function copyUnseen(text: string): boolean {
  const holder = document.createElement('span')
  holder.textContent = text
  // Out of sight rather than hidden, as hidden text can't be selected.
  holder.style.cssText =
    'position: fixed; top: 0; left: 0; opacity: 0; pointer-events: none; white-space: pre; user-select: text; -webkit-user-select: text'
  document.body.append(holder)
  const selection = window.getSelection()
  selection?.selectAllChildren(holder)
  const copied = copySelection()
  selection?.removeAllRanges()
  holder.remove()
  return copied
}
