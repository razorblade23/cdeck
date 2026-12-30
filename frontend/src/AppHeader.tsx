import { Fragment, type ReactNode } from 'react'
import { CONTROL_ICONS } from './controlIcons'
import { useDesk } from './desk/api'
import { deskNavCount } from './desk/deskView'
import { HeaderMenu, MenuRow } from './HeaderMenu'
import { WIDE_NAV, hasCaptureButton, menuGroups, type HeaderControl } from './headerControls'
import { Icon } from './icons'
import { useHeaderRoom, useNarrowScreen } from './layout'
import { PLACE_NAMES, lit, type Place } from './navPlace'
import { NavLight } from './NavLight'
import { SessionsMenu } from './tasks/SessionsMenu'
import { useTouchInput } from './touch'
import { NotificationsMenu } from './webPush/NotificationsMenu'

/**
 * The header of the Desk, the Board, the Workflows page and what opens over them: one that stays
 * while you go between them, so that its light can glide. The phone layout's Workflows page has a
 * header of its own instead. `switcher` is the Project switcher, where there is one.
 */
export function AppHeader({
  place,
  hasProjects,
  switcher,
  onOpen,
  onFocusView,
  onCapture,
}: {
  place: Place | null
  hasProjects: boolean
  switcher: ReactNode
  onOpen: (place: Place) => void
  onFocusView: () => void
  onCapture: () => void
}) {
  const narrow = useNarrowScreen()
  const touch = useTouchInput()
  const room = useHeaderRoom(touch)
  const deskCount = deskNavCount(useDesk().data?.needs_you)
  const light = lit(place, narrow)

  /** What a control of a page reads, the Desk's with its count. */
  const words = (control: Place) => (
    <>
      {PLACE_NAMES[control]}
      {control === 'desk' && deskCount && (
        <span className="desk-count" data-urgent>
          {deskCount.text}
        </span>
      )}
    </>
  )
  const ariaLabel = (control: Place) =>
    control === 'desk' && deskCount ? `Desk, ${deskCount.label}` : undefined

  const inMenu = light && (light.on === 'menu' || light.on === 'more') ? place : null
  const row = (control: HeaderControl) => {
    if (control === 'notifications') return <NotificationsMenu key={control} />
    if (control === 'focusView') {
      return (
        <MenuRow key={control} icon={CONTROL_ICONS.focusView} onClick={onFocusView}>
          Focus view
        </MenuRow>
      )
    }
    return (
      <MenuRow
        key={control}
        icon={CONTROL_ICONS[control]}
        current={control === inMenu}
        ariaLabel={ariaLabel(control)}
        onClick={() => onOpen(control)}
      >
        {words(control)}
      </MenuRow>
    )
  }
  const menu = {
    openPage: inMenu && PLACE_NAMES[inMenu],
    groups: menuGroups(hasProjects, narrow).map((group) => (
      <Fragment key={group[0]}>{group.map(row)}</Fragment>
    )),
  }

  if (narrow) {
    return (
      <header className="app-header" data-layout="phone">
        {switcher || <strong className="header-name">cdeck</strong>}
        <button onClick={onCapture}>Capture idea</button>
        <SessionsMenu />
        <HeaderMenu key="menu" label="Menu" {...menu} />
      </header>
    )
  }
  return (
    <header className="app-header" data-layout="wide" data-room={room}>
      <strong className="brand">cdeck</strong>
      <nav className="main-nav" aria-label="Main">
        <NavLight />
        {WIDE_NAV.map((control) => (
          <button
            key={control}
            type="button"
            className="nav-button"
            aria-label={ariaLabel(control)}
            aria-current={light?.on === 'nav' && light.control === control ? 'page' : undefined}
            onClick={() => onOpen(control)}
          >
            <Icon name={CONTROL_ICONS[control]} />
            {words(control)}
          </button>
        ))}
      </nav>
      <button type="button" className="nav-button" onClick={onFocusView}>
        <Icon name={CONTROL_ICONS.focusView} />
        Focus view
      </button>
      {switcher}
      <div className="header-end">
        {hasCaptureButton(narrow, touch) && (
          <button type="button" className="nav-button" onClick={onCapture}>
            <Icon name="lightbulb" />
            Capture idea
          </button>
        )}
        <NotificationsMenu />
        <SessionsMenu icon />
        <HeaderMenu key="more" label="More" icon="more" {...menu} />
      </div>
    </header>
  )
}
