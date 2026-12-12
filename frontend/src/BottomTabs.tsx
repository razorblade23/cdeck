import { bottomTabs } from './bottomTabs'
import { useDesk } from './desk/api'
import { deskNavCount } from './desk/deskView'
import { usePanes } from './layout'
import { useCurrentPath } from './navigation'

/**
 * The phone layout's bottom tabs, Desk | Board | Workflows. Nothing in two or three panes, or on a
 * page that fills the screen itself. `onSelect` goes to a tab's path.
 */
export function BottomTabs({ onSelect }: { onSelect: (path: string) => void }) {
  const deskCount = deskNavCount(useDesk().data?.needs_you)
  const tabs = bottomTabs(useCurrentPath(), usePanes(), deskCount)
  if (!tabs) return null
  return (
    <nav className="bottom-tabs" aria-label="Main">
      {tabs.map((tab) => (
        <button
          key={tab.key}
          type="button"
          aria-label={tab.ariaLabel}
          aria-current={tab.current ? 'page' : undefined}
          onClick={() => onSelect(tab.path)}
        >
          {tab.label}
        </button>
      ))}
    </nav>
  )
}
