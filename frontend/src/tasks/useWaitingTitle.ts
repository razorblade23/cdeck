import { useEffect } from 'react'
import { useWaitingCount } from './api'

/** Keeps the browser tab title at the count of Sessions waiting on you, such as "(2) cdeck". */
export function useWaitingTitle() {
  const waiting = useWaitingCount()
  useEffect(() => {
    document.title = waiting ? `(${waiting}) cdeck` : 'cdeck'
  }, [waiting])
}
