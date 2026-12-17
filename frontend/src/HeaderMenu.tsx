import { Fragment, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { Icon, type IconName } from './icons'
import { IconButton } from './IconButton'
import { LAYERS } from './layers'

// The room left between the menu and the window's left edge, in px, when it has to be moved.
const MENU_MARGIN = 8

/**
 * A menu of header controls, opened by a button reading `label`, or showing `icon` and named so:
 * **Menu** in the phone layout, **More** in the wide one. Its rows come in `groups`, with a thin
 * line between them. It closes when one of them is used, or on a press anywhere else.
 *
 * `openPage` names the page open, if that is one of its rows: the button is then lit, and says so.
 */
export function HeaderMenu({
  label,
  icon,
  openPage,
  groups,
}: {
  label: string
  icon?: IconName
  openPage: string | null
  groups: ReactNode[]
}) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLElement>(null)
  const detailId = useId()
  const detail = openPage && `${openPage} is open`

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
    <div ref={root} className="header-menu">
      {icon ? (
        <IconButton
          icon={icon}
          label={label}
          detail={detail}
          expanded={open}
          opensBelow
          current={openPage !== null}
          onClick={() => setOpen(!open)}
        />
      ) : (
        <button
          aria-expanded={open}
          aria-current={openPage !== null || undefined}
          aria-describedby={detail ? detailId : undefined}
          onClick={() => setOpen(!open)}
        >
          {label}
          {detail && (
            <span id={detailId} hidden>
              {detail}
            </span>
          )}
        </button>
      )}
      {open && (
        <nav
          ref={menu}
          aria-label={label}
          className="popover header-popover menu-rows"
          onClick={() => setOpen(false)}
          style={{ zIndex: LAYERS.headerMenu }}
        >
          {groups.map((group, index) => (
            <Fragment key={index}>
              {index > 0 && <hr />}
              {group}
            </Fragment>
          ))}
        </nav>
      )}
    </div>
  )
}

/** A row of the menu: an icon, then its words. Lit while the page it opens is `current`. */
export function MenuRow({
  icon,
  current = false,
  ariaLabel,
  onClick,
  children,
}: {
  icon: IconName
  current?: boolean
  ariaLabel?: string
  onClick: () => void
  children: ReactNode
}) {
  return (
    <button
      type="button"
      className="menu-row"
      aria-label={ariaLabel}
      aria-current={current ? 'page' : undefined}
      onClick={onClick}
    >
      <Icon name={icon} />
      {children}
    </button>
  )
}
