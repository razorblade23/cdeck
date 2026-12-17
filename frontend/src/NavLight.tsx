import { useLayoutEffect, useRef } from 'react'

/** Where an element lies in `nav`, untouched by the shrinking of a pressed button, in px. */
function boxIn(nav: HTMLElement, element: HTMLElement) {
  const around = nav.getBoundingClientRect()
  const rect = element.getBoundingClientRect()
  const style = getComputedStyle(element)
  const width = parseFloat(style.width)
  const height = parseFloat(style.height)
  return {
    x: rect.left + rect.width / 2 - width / 2 - around.left - nav.clientLeft,
    y: rect.top + rect.height / 2 - height / 2 - around.top - nav.clientTop,
    width,
    height,
  }
}

/**
 * The light around the button of the page open, for a positioned `nav` of buttons that this is put
 * in. It reads `aria-current="page"` from the buttons themselves, so that the two can't differ, and
 * glides when that moves to another one. When the button only moves or changes width, as with the
 * Desk's count, the light is simply there. With no page open it fades out.
 */
export function NavLight() {
  const ref = useRef<HTMLSpanElement>(null)

  useLayoutEffect(() => {
    const light = ref.current
    const nav = light?.parentElement
    if (!light || !nav) return
    let on: HTMLElement | null = null
    let at = ''

    const place = () => {
      const current = nav.querySelector<HTMLElement>('[aria-current="page"]')
      if (current) {
        const { x, y, width, height } = boxIn(nav, current)
        const next = `${x} ${y} ${width} ${height}`
        // The same place again must not cut a glide short.
        if (next !== at) {
          light.toggleAttribute('data-glide', on !== null && on !== current)
          light.style.transform = `translate(${x}px, ${y}px)`
          light.style.width = `${width}px`
          light.style.height = `${height}px`
          at = next
        }
      }
      light.toggleAttribute('data-on', current !== null)
      on = current
    }

    place()
    const pages = new MutationObserver(place)
    pages.observe(nav, { subtree: true, attributes: true, attributeFilter: ['aria-current'] })
    const sizes = new ResizeObserver(place)
    sizes.observe(nav)
    for (const child of nav.children) if (child !== light) sizes.observe(child)
    return () => {
      pages.disconnect()
      sizes.disconnect()
    }
  }, [])

  return <span ref={ref} className="nav-light" aria-hidden="true" />
}
