import { duration } from '../duration'
import { useNow } from '../useNow'

/** The time passed since a moment, which advances on screen by itself. */
export function Elapsed({ since }: { since: string }) {
  const now = useNow()
  // `now` can lie before a moment that has just passed, as can this device's clock.
  return <time dateTime={since}>{duration(now - Date.parse(since))}</time>
}
