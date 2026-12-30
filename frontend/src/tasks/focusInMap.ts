import { afterClosing } from '../navigation'
import { focusOnClose, mapButton, sameButton, type MapButton } from './mapFocus'

const buttonsOf = (map: HTMLElement, taskId: number) => [
  ...map.querySelectorAll<HTMLElement>(`[data-task-id="${taskId}"] button`),
]
const textsOf = (buttons: HTMLElement[]) => buttons.map((button) => button.textContent ?? '')

/** What to find a button of the Blocked view again by, or null for one that is in no item. */
export function mapButtonOf(button: HTMLElement): MapButton | null {
  const item = button.closest<HTMLElement>('[data-task-id]')
  if (!item) return null
  const buttons = [...item.querySelectorAll<HTMLElement>('button')]
  return mapButton(Number(item.dataset.taskId), textsOf(buttons), buttons.indexOf(button))
}

/** Gives the focus back to a button drawn anew, or to its item's title, without scrolling. */
export function focusSameButton(map: HTMLElement, was: MapButton) {
  const buttons = buttonsOf(map, was.taskId)
  const index = sameButton(textsOf(buttons), was)
  if (index !== null) buttons[index].focus({ preventScroll: true })
}

/**
 * Gives the focus back when the Task open is closed (see `focusOnClose`). With a number `pressed`,
 * what gets it is brought into view, which moves nothing while the number is where it was.
 */
export function focusMapOnClose(map: HTMLElement, opened: Parameters<typeof focusOnClose>[1]) {
  const target = focusOnClose((taskId) => textsOf(buttonsOf(map, taskId)), opened)
  if (!target) return
  const button = buttonsOf(map, target.taskId)[target.index]
  button.focus({ preventScroll: true })
  if (!opened.pressed || isInView(button)) return
  const bringIntoView = () => button.scrollIntoView({ block: 'center', inline: 'nearest' })
  bringIntoView()
  // Again on a phone, where the browser then puts back the scroll position from before.
  afterClosing(() => {
    if (document.activeElement === button && !isInView(button)) bringIntoView()
  })
}

/** Whether its middle can be seen: in the window and its scrolled group, and under nothing. */
function isInView(element: HTMLElement): boolean {
  const { left, top, width, height } = element.getBoundingClientRect()
  return element.contains(document.elementFromPoint(left + width / 2, top + height / 2))
}
