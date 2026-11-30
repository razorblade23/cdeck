import { useEffect, useRef, useState, type ReactNode } from 'react'
import { LAYERS } from './layers'

/**
 * The phone layout's menu of header controls. It closes when one of them is used, or on a press
 * anywhere else.
 */
export function HeaderMenu({ children, label = 'Menu' }: { children: ReactNode; label?: string }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPress = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener('pointerdown', onPress)
    return () => window.removeEventListener('pointerdown', onPress)
  }, [open])

  return (
    <div ref={root} style={{ position: 'relative', flexShrink: 0 }}>
      <button aria-expanded={open} onClick={() => setOpen(!open)}>
        {label}
      </button>
      {open && (
        <nav
          aria-label={label}
          className="popover"
          onClick={() => setOpen(false)}
          style={{
            position: 'absolute',
            right: 0,
            top: 'calc(100% + 4px)',
            zIndex: LAYERS.headerMenu,
            display: 'grid',
            gap: 8,
            width: 'max-content',
            background: 'Canvas',
            border: '1px solid #8884',
            borderRadius: 6,
            boxShadow: '0 4px 16px #0004',
            padding: '0.75rem',
          }}
        >
          {children}
        </nav>
      )}
    </div>
  )
}
