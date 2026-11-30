import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { disable, enable, sendTest, useWebPush } from './subscription'

// The room left between the wide layout's panel and the window's right edge, in px.
const PANEL_MARGIN = 8

/**
 * The header's control of Notifications in this browser: whether they are on, and enabling,
 * testing and disabling them. In the wide layout it is a button that opens a panel, which a press
 * anywhere else closes. In the phone layout it sits open in the header's menu.
 */
export function NotificationsMenu() {
  const { enabled } = useWebPush()
  const [open, setOpen] = useState(false)
  const narrow = useNarrowScreen()
  const root = useRef<HTMLDivElement>(null)
  const panel = useRef<HTMLElement>(null)

  useEffect(() => {
    if (!open) return
    const onPress = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener('pointerdown', onPress)
    return () => window.removeEventListener('pointerdown', onPress)
  }, [open])

  // The panel starts at the button's left edge, moved left as far as it takes to stay in the
  // window. Placed anew after each render and resize, as the header's controls move and wrap.
  useLayoutEffect(() => {
    const place = () => {
      const box = panel.current
      if (!box) return
      box.style.left = '0px'
      const room = document.documentElement.clientWidth - PANEL_MARGIN
      box.style.left = `${Math.min(0, room - box.getBoundingClientRect().right)}px`
    }
    place()
    window.addEventListener('resize', place)
    return () => window.removeEventListener('resize', place)
  })

  if (narrow) {
    return (
      <section
        aria-label="Notifications"
        // A press in here leaves the menu open, to show what came of it.
        onClick={(e) => e.stopPropagation()}
        style={{ width: '16rem', maxWidth: '75vw' }}
      >
        <NotificationControls />
      </section>
    )
  }

  return (
    <div ref={root} style={{ position: 'relative' }}>
      <button aria-expanded={open} onClick={() => setOpen(!open)}>
        Notifications: {enabled ? 'on' : 'off'}
      </button>
      {open && (
        <section
          ref={panel}
          className="popover"
          aria-label="Notifications"
          style={{
            position: 'absolute',
            top: 'calc(100% + 4px)',
            zIndex: LAYERS.headerMenu,
            width: '20rem',
            maxWidth: '80vw',
            background: 'Canvas',
            border: '1px solid #8884',
            borderRadius: 6,
            boxShadow: '0 4px 16px #0004',
            padding: '0.75rem',
          }}
        >
          <NotificationControls />
        </section>
      )}
    </div>
  )
}

function NotificationControls() {
  const { enabled, unavailable, lapsed, pending, problem, testSent } = useWebPush()
  return (
    <div style={{ display: 'grid', gap: 8, overflowWrap: 'anywhere' }}>
      <span>Notifications are {enabled ? 'on' : 'off'} in this browser.</span>
      {enabled ? (
        <button disabled={pending} onClick={sendTest}>
          Send test notification
        </button>
      ) : (
        <button disabled={pending || unavailable !== null} onClick={enable}>
          Enable notifications
        </button>
      )}
      {(enabled || lapsed) && (
        <button disabled={pending} onClick={disable}>
          Disable notifications
        </button>
      )}
      {pending && <span role="status">Working…</span>}
      {testSent && <span role="status">Test sent. It should appear in a moment.</span>}
      {unavailable !== null ? (
        <span role="alert">{unavailable}</span>
      ) : (
        problem !== null && (
          <span role="alert" style={{ color: 'crimson' }}>
            {problem}
          </span>
        )
      )}
    </div>
  )
}
