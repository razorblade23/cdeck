import { useLayoutEffect, useRef, useState, type FocusEvent, type MouseEvent, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { Icon } from '../icons'
import { bodyIsCut } from './panelParts'

/**
 * A Task's rendered Body, cut to its first lines with **Show all** when that hides a worthwhile
 * part of it. It goes by the rendered height, measured again whenever that changes, as when a
 * diagram is drawn. What is hidden, or dimmed by the fade, opens by itself once the focus goes into
 * it, as does the Body when a link in it points to another part of it.
 */
export function ClampedBody({ children }: { children: ReactNode }) {
  const clip = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)
  const [long, setLong] = useState(false)
  const [open, setOpen] = useState(false)
  // Only a press of the button is animated, not a Body that is measured or grows.
  const [animated, setAnimated] = useState(false)

  useLayoutEffect(() => {
    const box = content.current
    if (!box) return
    const measure = () => {
      const lineHeight = parseFloat(getComputedStyle(box).lineHeight)
      setLong(bodyIsCut(box.getBoundingClientRect().height, lineHeight))
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    return () => observer.disconnect()
  }, [])

  const cut = long && !open

  function showAllNow() {
    setAnimated(false)
    setOpen(true)
  }

  function onFocus(event: FocusEvent) {
    if (!cut || !clip.current) return
    // The fade's height is set in the CSS alone.
    const fade = parseFloat(getComputedStyle(clip.current, '::after').height)
    const clearUntil = clip.current.getBoundingClientRect().bottom - fade
    if (event.target.getBoundingClientRect().bottom > clearUntil) showAllNow()
  }

  function onClickCapture(event: MouseEvent) {
    if (!cut || !(event.target instanceof Element)) return
    // Shown before the link is followed, so that there is somewhere to scroll to.
    if (event.target.closest('a[href^="#"]')) flushSync(showAllNow)
  }

  function showLess() {
    const top = clip.current?.getBoundingClientRect().top ?? 0
    // With its start in view the button comes up into view too. Otherwise it would leave the
    // window while the Body shrinks, so that happens at once and the button is scrolled to.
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
        className="task-body-clip"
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
