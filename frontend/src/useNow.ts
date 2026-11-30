import { useEffect, useState } from 'react'

// How often the time is brought up to date, so that what depends on it is never further behind.
const TICK_MS = 5_000

/** The time now, in epoch milliseconds, which advances on screen by itself. */
export function useNow(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), TICK_MS)
    return () => window.clearInterval(timer)
  }, [])
  return now
}
