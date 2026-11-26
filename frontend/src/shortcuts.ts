import { useEffect } from 'react'

// The inputs that are not typed into.
const UNTYPED_INPUTS = ['button', 'checkbox', 'radio', 'reset', 'submit']

/** Whether the element is one that text is typed into, a Terminal's input included. */
export function isTextField(element: unknown): boolean {
  if (element instanceof HTMLInputElement) return !UNTYPED_INPUTS.includes(element.type)
  if (!(element instanceof HTMLElement)) return false
  return element.isContentEditable || element.tagName === 'TEXTAREA'
}

/** True while the user is typing somewhere, a Terminal included, whose input is a textarea. */
function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)
}

/**
 * Calls `onPress` when `key` is pressed without Ctrl, Meta or Alt, except while typing in an
 * input, and not at all unless `enabled`.
 */
export function useShortcut(key: string, onPress: () => void, enabled = true) {
  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== key || e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return
      e.preventDefault()
      onPress()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [key, onPress, enabled])
}
