import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type MouseEvent,
  type FocusEvent,
  type PointerEvent,
  type RefObject,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'
import { Icon, type IconName } from './icons'
import { LAYERS } from './layers'
import { tipPlacement } from './tipPlacement'

// How long a mouse rests on a control before its tooltip shows, how long a finger holds it, and
// how long the tooltip stays once the finger lifts.
const HOVER_DELAY_MS = 400
const HOLD_DELAY_MS = 450
const HOLD_LINGER_MS = 1500
// A finger that travels further than this is scrolling, not holding.
const HOLD_SLOP_PX = 10

type Common = {
  /** None for a control that shows a short text of its own instead, as a chip. */
  icon?: IconName
  /** The action, in words: its accessible name and the tooltip's first line. */
  label: string
  /** More about it, such as why it can't be used: the tooltip's second line, and its description. */
  detail?: string | null
  /** `outline` has the ground and edge of a default button. */
  variant?: 'primary' | 'danger' | 'outline'
  /** Marked as in use, as a control whose choice isn't the default. */
  marked?: boolean
  children?: ReactNode
}

type ButtonProps = Common & {
  href?: undefined
  /** Can't be used. Still focusable and hovered, so that its tooltip can say why. */
  disabled?: boolean
  expanded?: boolean
  /** For a chip: the state whose colour it wears (`data-tone`), which it keeps while disabled. */
  tone?: string
  /** What it expands lies right under it, where its tooltip would: none is shown while open. */
  opensBelow?: boolean
  /** Holds the page that is open, as a menu's button does: `aria-current`, and lit. */
  current?: boolean
  /** A toggle that is on: `aria-pressed`. Leave out for a control that isn't a toggle. */
  pressed?: boolean
} & (
    | { onClick: () => void; pressShowsTip?: undefined }
    /** It only tells something: a press, a short tap included, shows its tooltip and leaves it. */
    | { onClick?: undefined; pressShowsTip: true }
  )

type LinkProps = Common & {
  href: string
  onClick?: (event: MouseEvent<HTMLAnchorElement>) => void
  target?: string
}

/**
 * A control shown as an icon alone, which names itself in a tooltip: on hover or keyboard focus, or
 * by touch on a press held for a moment, which then doesn't also press it. With `pressShowsTip` any
 * press shows it. A link with `href`, otherwise a button.
 */
export function IconButton(props: ButtonProps | LinkProps) {
  const tip = useTip(props.href === undefined && props.pressShowsTip)
  const detailId = useId()
  const describedBy = props.detail ? detailId : undefined
  const content = (
    <>
      {props.icon && <Icon name={props.icon} />}
      {props.children}
      {props.detail && (
        <span id={detailId} className="sr-only">
          {props.detail}
        </span>
      )}
    </>
  )
  const tooltip = tip.shown && (
    <Tooltip anchor={tip.anchor} label={props.label} detail={props.detail} />
  )

  if (props.href !== undefined) {
    return (
      <>
        <a
          ref={tip.anchor as RefObject<HTMLAnchorElement>}
          {...tip.handlers}
          className={props.icon ? 'icon-button' : 'icon-button chip-button'}
          data-variant={props.variant}
          data-marked={props.marked || undefined}
          href={props.href}
          target={props.target}
          rel={props.target ? 'noreferrer' : undefined}
          aria-label={props.label}
          aria-describedby={describedBy}
          onClick={(event) => {
            if (tip.swallowClick(event)) return
            props.onClick?.(event)
          }}
        >
          {content}
        </a>
        {tooltip}
      </>
    )
  }
  const { disabled, onClick, expanded, opensBelow, current, pressed, tone } = props
  return (
    <>
      <button
        ref={tip.anchor as RefObject<HTMLButtonElement>}
        {...tip.handlers}
        type="button"
        className={props.icon ? 'icon-button' : 'icon-button chip-button'}
        data-variant={props.variant}
        data-marked={props.marked || undefined}
        data-tone={tone}
        aria-label={props.label}
        aria-describedby={describedBy}
        aria-disabled={disabled || undefined}
        aria-expanded={expanded}
        aria-current={current || undefined}
        aria-pressed={pressed}
        onClick={(event) => {
          if (tip.swallowClick(event) || disabled) return
          if (onClick) onClick()
          else tip.show()
        }}
      >
        {content}
      </button>
      {!(expanded && opensBelow) && tooltip}
    </>
  )
}

/**
 * When a control's tooltip shows, and the handlers that decide it. With `pressShows`, a mouse press
 * doesn't put it away.
 */
function useTip(pressShows = false) {
  const anchor = useRef<HTMLElement>(null)
  const [shown, setShown] = useState(false)
  const timer = useRef<number | undefined>(undefined)
  // Set once a held finger has shown the tooltip, so that lifting it presses nothing.
  const held = useRef(false)
  const start = useRef<{ x: number; y: number } | null>(null)

  const later = (ms: number, then: () => void) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(then, ms)
  }
  const hide = () => {
    window.clearTimeout(timer.current)
    setShown(false)
  }
  /** Shows it at once, until something puts it away. */
  const show = () => {
    window.clearTimeout(timer.current)
    setShown(true)
  }

  useEffect(() => () => window.clearTimeout(timer.current), [])
  // Escape, a scroll or a press elsewhere puts it away, as it no longer stands by its control.
  useEffect(() => {
    if (!shown) return
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && hide()
    const onAway = (event: Event) => {
      if (!anchor.current?.contains(event.target as Node)) hide()
    }
    document.addEventListener('keydown', onKey)
    window.addEventListener('scroll', hide, true)
    document.addEventListener('pointerdown', onAway)
    return () => {
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', hide, true)
      document.removeEventListener('pointerdown', onAway)
    }
  }, [shown])

  const handlers = {
    onPointerEnter(event: PointerEvent) {
      if (event.pointerType === 'mouse') later(HOVER_DELAY_MS, () => setShown(true))
    },
    onPointerLeave(event: PointerEvent) {
      if (event.pointerType === 'mouse') hide()
    },
    onPointerDown(event: PointerEvent) {
      if (event.pointerType === 'mouse') {
        if (!pressShows) hide()
        return
      }
      held.current = false
      start.current = { x: event.clientX, y: event.clientY }
      later(HOLD_DELAY_MS, () => {
        held.current = true
        setShown(true)
      })
    },
    onPointerMove(event: PointerEvent) {
      const from = start.current
      if (!from || held.current) return
      if (Math.hypot(event.clientX - from.x, event.clientY - from.y) > HOLD_SLOP_PX) {
        start.current = null
        window.clearTimeout(timer.current)
      }
    },
    onPointerUp(event: PointerEvent) {
      if (event.pointerType === 'mouse') return
      start.current = null
      if (held.current) later(HOLD_LINGER_MS, () => setShown(false))
      else window.clearTimeout(timer.current)
    },
    onPointerCancel() {
      start.current = null
      if (!held.current) window.clearTimeout(timer.current)
    },
    // A held finger would otherwise open the browser's own menu.
    onContextMenu(event: MouseEvent) {
      if (start.current || held.current) event.preventDefault()
    },
    onFocus(event: FocusEvent<HTMLElement>) {
      if (event.currentTarget.matches(':focus-visible')) setShown(true)
    },
    onBlur: hide,
  }

  /** Whether this click ends a held press, and so must do nothing. */
  function swallowClick(event: MouseEvent) {
    if (!held.current) return false
    held.current = false
    event.preventDefault()
    return true
  }

  return { anchor, shown, show, handlers, swallowClick }
}

/** The tooltip itself, over everything, by its control and inside the window. */
function Tooltip({
  anchor,
  label,
  detail,
}: {
  anchor: RefObject<HTMLElement | null>
  label: string
  detail?: string | null
}) {
  const tip = useRef<HTMLSpanElement>(null)
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null)
  useLayoutEffect(() => {
    if (!anchor.current || !tip.current) return
    const { left, top } = tipPlacement(
      anchor.current.getBoundingClientRect(),
      tip.current.getBoundingClientRect(),
      { width: window.innerWidth, height: window.innerHeight },
    )
    setPlace({ left, top })
  }, [anchor, label, detail])
  return createPortal(
    // Hidden from assistive technology, which hears the control's name and description instead.
    <span
      ref={tip}
      className="tooltip"
      aria-hidden="true"
      style={{
        zIndex: LAYERS.tooltip,
        ...(place ? { left: place.left, top: place.top } : { visibility: 'hidden' }),
      }}
    >
      <span className="tooltip-label">
        {/* A Task's number stays whole where the line wraps, rather than break after its hyphen. */}
        {label.split(/(\bT-\d+,?)/).map((text, i) =>
          i % 2 ? (
            <span key={i} className="tooltip-number">
              {text}
            </span>
          ) : (
            text
          ),
        )}
      </span>
      {detail && <span className="tooltip-detail">{detail}</span>}
    </span>,
    document.body,
  )
}
