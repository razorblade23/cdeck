import { useEffect, useEffectEvent } from 'react'
import { deskKeyAction, type DeskKeyAction, type KeyPress } from './desk/deskKeys.ts'
import { usePanes } from './layout'
import { isPageKey } from './pageKeys.ts'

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
 * Calls `onKey` for each keydown on the window that is the page's while `enabled` (see
 * `isPageKey`): none while a dialog, quick capture or a menu is open, nor the repeats of a key
 * first pressed then.
 */
function usePageKeys(onKey: (e: KeyboardEvent) => void, enabled: boolean) {
  const handle = useEffectEvent(onKey)
  useEffect(() => {
    if (!enabled) return
    let forPage = false
    // Looked for before anything else has the event, as what a key closes may be gone after.
    const before = (e: KeyboardEvent) => {
      forPage = isPageKey(e.repeat, somethingIsOver(), forPage)
    }
    const after = (e: KeyboardEvent) => {
      if (forPage) handle(e)
    }
    window.addEventListener('keydown', before, true)
    window.addEventListener('keydown', after)
    return () => {
      window.removeEventListener('keydown', before, true)
      window.removeEventListener('keydown', after)
    }
  }, [enabled])
}

/**
 * Calls `onPress` when Escape is pressed while `enabled`, except while typing in a field, and while
 * a dialog or a menu is open, whether or not Escape closes that. What handles Escape itself, such as
 * **Move**, stops the event.
 */
export function useEscape(onPress: () => void, enabled = true) {
  usePageKeys((e) => {
    // A key held down closes one thing, not what is under it too.
    if (e.key !== 'Escape' || e.repeat || e.defaultPrevented || isTyping(e.target)) return
    onPress()
  }, enabled)
}

function targetKind(target: EventTarget | null): KeyPress['target'] {
  if (isTextField(target) || target instanceof HTMLSelectElement) return 'text'
  if (target instanceof HTMLElement && target.closest('button, a, summary')) return 'control'
  return 'other'
}

/**
 * Calls `onAction` for the Desk's keyboard shortcuts (see `deskKeyAction`) on desktop, while
 * `enabled` and nothing is open over the page (see `usePageKeys`). Several may listen at once; each
 * acts on the actions it owns.
 */
export function useDeskKeys(onAction: (action: DeskKeyAction) => void, enabled = true) {
  const panes = usePanes()
  usePageKeys((e) => {
    // Named one by one: an event's properties are getters, which a spread leaves out.
    const { key, ctrlKey, metaKey, altKey, shiftKey } = e
    const press = { key, ctrlKey, metaKey, altKey, shiftKey, target: targetKind(e.target) }
    const action = deskKeyAction(press, panes)
    if (!action) return
    e.preventDefault()
    onAction(action)
  }, enabled)
}
