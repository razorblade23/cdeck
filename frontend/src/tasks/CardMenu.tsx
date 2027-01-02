import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { IconButton } from '../IconButton'
import type { IconName } from '../icons'
import { LAYERS } from '../layers'
import { cardMenuPlacement } from './cardMenuPlacement'

// The room kept between a menu and the window's edges, in px.
const MARGIN = 8

/**
 * What a menu opened from `anchor` must stay inside: the window, above the phone layout's bottom
 * tabs, and any block around it that cuts off what is beside it, as Now does in the wide layout.
 */
function boundsOf(anchor: Element) {
  const tabs = document.querySelector('.bottom-tabs')?.getBoundingClientRect()
  const bounds = {
    left: MARGIN,
    right: document.documentElement.clientWidth - MARGIN,
    top: MARGIN,
    bottom: (tabs?.height ? tabs.top : window.innerHeight) - MARGIN,
  }
  for (let at = anchor.parentElement; at && at !== document.body; at = at.parentElement) {
    if (getComputedStyle(at).overflowX === 'visible') continue
    const box = at.getBoundingClientRect()
    bounds.left = Math.max(bounds.left, box.left)
    bounds.right = Math.min(bounds.right, box.right)
  }
  return bounds
}

function Content({
  close,
  children,
}: {
  close: () => void
  children: (close: () => void) => ReactNode
}) {
  return children(close)
}

/**
 * An icon in a Card's action bar with a menu, which lies over the Cards below rather than pushing
 * them down. The focus goes into it as it opens. It closes on Escape and with `close`, both of
 * which put the focus back on the icon, on a press anywhere else, and when the focus leaves it, so
 * that only one is open at a time.
 */
export function CardMenu({
  icon,
  label,
  detail,
  marked,
  disabled,
  name,
  className,
  unfolds,
  children,
}: {
  icon: IconName
  label: string
  detail?: string | null
  marked?: boolean
  disabled?: boolean
  /** What the menu itself is called. */
  name: string
  className: string
  /** What it holds can grow while it is open. */
  unfolds?: boolean
  children: (close: () => void) => ReactNode
}) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLSpanElement>(null)
  const menu = useRef<HTMLDivElement>(null)

  // The focus first, so that a dialog the choice opens takes it after this.
  const close = useCallback(() => {
    root.current?.querySelector<HTMLElement>('.icon-button')?.focus()
    setOpen(false)
  }, [])

  useEffect(() => {
    if (!open) return
    const onPress = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close()
    }
    window.addEventListener('pointerdown', onPress)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('pointerdown', onPress)
      window.removeEventListener('keydown', onKey)
    }
  }, [open, close])

  useLayoutEffect(() => {
    const anchor = root.current
    const box = menu.current
    if (!open || !anchor || !box) return
    function place(anchor: HTMLElement, box: HTMLElement) {
      const bounds = boundsOf(anchor)
      box.style.maxHeight = ''
      box.style.maxWidth = `${bounds.right - bounds.left}px`
      // Not its rectangle, which the opening motion scales.
      const size = { width: box.offsetWidth, height: box.offsetHeight }
      const { up, shift, maxHeight } = cardMenuPlacement(
        anchor.getBoundingClientRect(),
        size,
        bounds,
        unfolds,
      )
      box.style.right = `${-shift}px`
      box.style.top = up ? '' : 'calc(100% + 4px)'
      box.style.bottom = up ? 'calc(100% + 4px)' : ''
      box.style.maxHeight = `${maxHeight}px`
    }
    place(anchor, box)
    const first = box.querySelector<HTMLElement>('button:not(:disabled)')
    ;(first ?? box).focus({ preventScroll: true })
    const onResize = () => place(anchor, box)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [open, unfolds])

  return (
    <span
      ref={root}
      className="card-menu-anchor"
      onBlur={(e) => {
        const to = e.relatedTarget
        if (open && to && !root.current?.contains(to)) setOpen(false)
      }}
    >
      <IconButton
        icon={icon}
        label={label}
        detail={detail}
        marked={marked}
        expanded={open}
        opensBelow
        disabled={disabled}
        onClick={() => setOpen(!open)}
      />
      {open && (
        <div
          ref={menu}
          role="group"
          aria-label={name}
          tabIndex={-1}
          className={`popover card-menu ${className}`}
          style={{ zIndex: LAYERS.cardMenu }}
        >
          <Content close={close}>{children}</Content>
        </div>
      )}
    </span>
  )
}
