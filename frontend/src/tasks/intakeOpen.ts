/**
 * Asking a Project's Board, from outside it, to show Intake open: unfolded in the wide layout, its
 * tab chosen on the phone. A Board starts with Intake folded, and only this opens it for you. The
 * request is kept until a Board of that Project takes it, so the caller can go to it afterwards.
 */

// The `.ts` extension lets node's test runner load this file.
import { setBoardChoice } from './boardChoices.ts'

let wanted: number | null = null
const listeners = new Set<() => void>()

/** Open Intake on the Project's Board, whose Cards are shown in place of a Blocked view. */
export function openIntake(projectId: number) {
  wanted = projectId
  setBoardChoice(projectId, { view: 'cards' })
  listeners.forEach((listener) => listener())
}

/** Whether Intake was asked for on this Project's Board. Taking it forgets the request. */
export function takeIntakeRequest(projectId: number): boolean {
  if (wanted !== projectId) return false
  wanted = null
  return true
}

/** For a Board on screen: told of each request. Returns how to stop being told. */
export function onIntakeRequest(listener: () => void): () => void {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}
