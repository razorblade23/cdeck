import { useEffect, useRef } from 'react'

/** Whether the component is still on screen, for work that ends after it may have left. */
export function useMounted() {
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  return mounted
}
