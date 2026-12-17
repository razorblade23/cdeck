import { useEffect, useRef } from 'react'
import { deskKeyAction, type DeskKeyAction, type KeyPress } from './desk/deskKeys.ts'
import { usePanes } from './layout'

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

function targetKind(target: EventTarget | null): KeyPress['target'] {
  if (isTextField(target) || target instanceof HTMLSelectElement) return 'text'
  if (target instanceof HTMLElement && target.closest('button, a, summary')) return 'control'
  return 'other'
}

/**
 * Calls `onAction` for the Desk's keyboard shortcuts (see `deskKeyAction`) on desktop, while
 * `enabled`. Several may listen at once; each acts on the actions it owns.
 */
export function useDeskKeys(onAction: (action: DeskKeyAction) => void, enabled = true) {
  const panes = usePanes()
  const latest = useRef(onAction)
  useEffect(() => {
    latest.current = onAction
  })
  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      // Named one by one: an event's properties are getters, which a spread leaves out.
      const { key, ctrlKey, metaKey, altKey, shiftKey } = e
      const press = { key, ctrlKey, metaKey, altKey, shiftKey, target: targetKind(e.target) }
      const action = deskKeyAction(press, panes)
      if (!action) return
      e.preventDefault()
      latest.current(action)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [panes, enabled])
}
