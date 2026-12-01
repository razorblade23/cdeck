import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { LAYERS } from './layers'

// The room left between the menu and the window's left edge, in px, when it has to be moved.
const MENU_MARGIN = 8

/**
 * A menu of header controls, opened by a button reading `label`: **Menu** in the phone layout,
 * **More** in the wide one. It closes when one of them is used, or on a press anywhere else.
 */
export function HeaderMenu({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLElement>(null)

  useEffect(() => {
    if (!open) return
    const onPress = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener('pointerdown', onPress)
    return () => window.removeEventListener('pointerdown', onPress)
  }, [open])

  // The menu ends at the button's right edge, moved right as far as it takes to stay in the
  // window: in the wide layout the header's controls wrap, and can leave the button at the left.
  useLayoutEffect(() => {
    const place = () => {
      const box = menu.current
      if (!box) return
      box.style.right = '0px'
      box.style.right = `${Math.min(0, box.getBoundingClientRect().left - MENU_MARGIN)}px`
    }
    place()
    window.addEventListener('resize', place)
    return () => window.removeEventListener('resize', place)
  })

  return (
    <div ref={root} style={{ position: 'relative', flexShrink: 0 }}>
      <button aria-expanded={open} onClick={() => setOpen(!open)}>
        {label}
      </button>
      {open && (
        <nav
          ref={menu}
          aria-label={label}
          className="popover"
          onClick={() => setOpen(false)}
          style={{
            position: 'absolute',
            top: 'calc(100% + 4px)',
            zIndex: LAYERS.headerMenu,
            display: 'grid',
            gap: 8,
            width: 'max-content',
            padding: '0.75rem',
          }}
        >
          {children}
        </nav>
      )}
    </div>
  )
}
