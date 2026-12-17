import { bottomTabs } from './bottomTabs'
import { CONTROL_ICONS } from './controlIcons'
import { useDesk } from './desk/api'
import { deskNavCount } from './desk/deskView'
import { Icon } from './icons'
import { usePanes } from './layout'
import { NavLight } from './NavLight'
import type { Place } from './navPlace'

/**
 * The phone layout's bottom tabs, Desk | Board | Workflows, the one of the `place` open lit. Nothing
 * in two or three panes, or on a page that fills the screen itself. `onSelect` goes to a tab's path.
 */
export function BottomTabs({
  place,
  onSelect,
}: {
  place: Place | null
  onSelect: (path: string) => void
}) {
  const deskCount = deskNavCount(useDesk().data?.needs_you)
  const tabs = bottomTabs(place, usePanes(), deskCount)
  if (!tabs) return null
  return (
    <nav className="bottom-tabs" aria-label="Main">
      <NavLight />
      {tabs.map((tab) => (
        <button
          key={tab.key}
          type="button"
          aria-label={tab.ariaLabel}
          aria-current={tab.current ? 'page' : undefined}
          onClick={() => onSelect(tab.path)}
        >
          <span className="bottom-tab-icon">
            <Icon name={CONTROL_ICONS[tab.key]} />
            {tab.count && (
              <span className="desk-count" data-urgent>
                {tab.count}
              </span>
            )}
          </span>
          {tab.label}
        </button>
      ))}
    </nav>
  )
}
