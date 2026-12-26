// Pantry with one Session, at work on the only Task in Now.
import { COOK, replay, seed as withSessions } from './sessions.mjs'

export { replay }
export const seed = (place) => withSessions(place, [{ task: COOK, recording: 'cook-times', to: 9, state: 3, minutes: 3 }])
