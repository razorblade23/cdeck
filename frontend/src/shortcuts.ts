import { useEffect, useEffectEvent, useRef } from 'react'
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

// What Escape is for before the page itself: a dialog, quick capture or an open menu.
const OVER_THE_PAGE = 'dialog[open], [role="dialog"], .popover'

const somethingIsOver = () =>
  [...document.querySelectorAll(OVER_THE_PAGE)].some((element) => element.checkVisibility())

/**
 * Calls `onPress` when Escape is pressed while `enabled`, except while typing in a field, and while
 * a dialog or a menu is open, whether or not Escape closes that. What handles Escape itself, such as
 * **Move**, stops the event.
 */
export function useEscape(onPress: () => void, enabled = true) {
  const press = useEffectEvent(onPress)
  useEffect(() => {
    if (!enabled) return
    // Looked for before anything else has the event, as one that Escape closes may be gone after.
    let free = false
    const before = (e: KeyboardEvent) => {
      // A key held down closes one thing, not what is under it too.
      free = e.key === 'Escape' && !e.repeat && !isTyping(e.target) && !somethingIsOver()
    }
    const after = (e: KeyboardEvent) => {
      if (!free || e.key !== 'Escape' || e.defaultPrevented) return
      press()
    }
    window.addEventListener('keydown', before, true)
    window.addEventListener('keydown', after)
    return () => {
      window.removeEventListener('keydown', before, true)
      window.removeEventListener('keydown', after)
    }
  }, [enabled])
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
