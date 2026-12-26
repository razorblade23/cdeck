// Pantry with Parallel Sessions: three at once on the Child Tasks of one Parent Task, and a Task whose
// Session was stopped after its work, with the Handoff note cdeck made of it.
import { COOK, PARALLEL, replay, seed as withSessions } from './sessions.mjs'

export { replay }
export const seed = (place) => withSessions(place, PARALLEL, [{ task: COOK, recording: 'cook-times', to: 'ready', minutes: 25 }])
