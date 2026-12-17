import { useSyncExternalStore } from 'react'
import type { BoardView } from './BoardViewSwitch'

/** How the Board of a Project is shown: its view, and the Labels it is narrowed to. */
type BoardChoice = { view: BoardView; labels: string[] }

const FIRST: BoardChoice = { view: 'cards', labels: [] }

/**
 * What was chosen on the Board of each Project, by its id. Held outside `App`, so that it outlasts
 * opening a Run on a phone, a Terminal or the Focus view, and only until a reload.
 */
let choices: ReadonlyMap<number, BoardChoice> = new Map()
const listeners = new Set<() => void>()

function subscribe(onChange: () => void) {
  listeners.add(onChange)
  return () => {
    listeners.delete(onChange)
  }
}

export function setBoardChoice(projectId: number, changed: Partial<BoardChoice>) {
  choices = new Map(choices).set(projectId, { ...FIRST, ...choices.get(projectId), ...changed })
  listeners.forEach((listener) => listener())
}

/** The choice for this Project's Board: its Cards, all of them, until you make one. */
export const useBoardChoice = (projectId: number | undefined): BoardChoice =>
  useSyncExternalStore(subscribe, () =>
    projectId === undefined ? FIRST : (choices.get(projectId) ?? FIRST),
  )
