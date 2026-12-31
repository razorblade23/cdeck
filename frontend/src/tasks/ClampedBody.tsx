import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type FocusEvent,
  type MouseEvent,
  type ReactNode,
} from 'react'
import { flushSync } from 'react-dom'
import { Icon } from '../icons'
import { BODY_LINES, bodyIsCut, detailsOpened } from './panelParts'

/**
 * A long rendered text, such as a Task's Body or a Note, cut to its first `lines` with **Show all**
 * when that hides a worthwhile part of it. It goes by the rendered height, measured again whenever that changes, as when a
 * diagram is drawn. What is hidden, or dimmed by the fade, opens by itself once the focus goes into
 * it, as does the text when a link in it points to another part of it. A `<details>` opened in it
 * shows all of it too, so that what was just opened is never hidden. With `whole` it is not cut at
 * all.
 */
export function ClampedBody({ whole, ...props }: Cut & { whole?: boolean }) {
  return whole ? props.children : <Clamped {...props} />
}

type Cut = {
  children: ReactNode
  /** How many lines it shows while cut. */
  lines?: number
}

function Clamped({
  children,
  lines = BODY_LINES,
}: Cut) {
  const clipId = useId()
  const clip = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)
  const [long, setLong] = useState(false)
  const [open, setOpen] = useState(false)
  // Only a press of the button is animated, not a text that is measured or grows.
  const [animated, setAnimated] = useState(false)

  useLayoutEffect(() => {
    const box = content.current
    if (!box) return
    let closed: ReadonlySet<HTMLDetailsElement> = new Set()
    const measure = () => {
      const details = [...box.querySelectorAll('details')]
      if (detailsOpened(closed, details)) showAllNow()
      closed = new Set(details.filter((one) => !one.open))
      const lineHeight = parseFloat(getComputedStyle(box).lineHeight)
      setLong(bodyIsCut(box.getBoundingClientRect().height, lineHeight, lines))
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    return () => observer.disconnect()
  }, [lines])

  const cut = long && !open

  function showAllNow() {
    setAnimated(false)
    setOpen(true)
  }

  function onFocus(event: FocusEvent) {
    if (!cut || !clip.current) return
    // The fade's height is set in the CSS alone, registered as a length, so that it reads in px.
    const fade = parseFloat(getComputedStyle(clip.current).getPropertyValue('--clamp-fade'))
    const clearUntil = clip.current.getBoundingClientRect().bottom - fade
    if (event.target.getBoundingClientRect().bottom <= clearUntil) return
    // The browser scrolled to it, if at all, inside the cut text. Shown at once, it is scrolled to
    // where it is now. A press of the mouse needs no scroll, which could move the link from under it.
    flushSync(showAllNow)
    if (event.target.matches(':focus-visible')) event.target.scrollIntoView({ block: 'nearest' })
  }

  function onClickCapture(event: MouseEvent) {
    if (!cut || !(event.target instanceof Element)) return
    // Shown before the link is followed, so that there is somewhere to scroll to.
    if (event.target.closest('a[href^="#"]')) flushSync(showAllNow)
  }

  function showLess() {
    const top = clip.current?.getBoundingClientRect().top ?? 0
    // With its start in view the button comes up into view too. Otherwise it would leave the
    // window while the text shrinks, so that happens at once and the button is scrolled to.
    const startInView = top >= 0
    flushSync(() => {
      setAnimated(startInView)
      setOpen(false)
    })
    if (!startInView) toggle.current?.scrollIntoView({ block: 'nearest' })
  }

  return (
    <div className="task-body">
      <div
        ref={clip}
        id={clipId}
        className="task-body-clip"
        style={{ '--clamp-lines': lines } as CSSProperties}
        data-long={long || undefined}
        data-cut={cut || undefined}
        data-animated={animated || undefined}
        onFocus={onFocus}
        onClickCapture={onClickCapture}
      >
        <div ref={content}>{children}</div>
      </div>
      {long && (
        <button
          ref={toggle}
          type="button"
          className="quiet-button task-body-toggle"
          aria-expanded={open}
          aria-controls={clipId}
          onClick={() => {
            if (open) return showLess()
            setAnimated(true)
            setOpen(true)
          }}
        >
          <Icon name="chevronDown" className="fold-chevron" />
          {open ? 'Show less' : 'Show all'}
        </button>
      )}
    </div>
  )
}
