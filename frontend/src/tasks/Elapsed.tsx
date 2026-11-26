import { useEffect, useState } from 'react'

// How often a duration on screen is brought up to date. It shows whole minutes, so it is never
// further behind than this.
const TICK_MS = 5_000

/** The time passed since a moment, which advances on screen by itself. */
export function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), TICK_MS)
    return () => window.clearInterval(timer)
  }, [])
  // `now` can lie before a moment that has just passed, as can this device's clock.
  return <time dateTime={since}>{duration(now - Date.parse(since))}</time>
}

function duration(milliseconds: number): string {
  const minutes = Math.floor(milliseconds / 60_000)
  if (minutes < 1) return '<1 min'
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ${minutes % 60} min`
  return `${Math.floor(hours / 24)} d ${hours % 24} h`
}
