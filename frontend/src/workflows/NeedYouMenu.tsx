import { useState } from 'react'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { useRunsNeedingYou } from './api'
import { needYouButton, needYouRows } from './needYou'
import { openRunDrawer } from './overlays'

/**
 * The header's `◆ n`, shown only while Runs need you, in any Project. It opens a list of them, each
 * opening its Run's drawer. In the phone layout the list spans the `<header>` this must be in.
 */
export function NeedYouMenu() {
  const [open, setOpen] = useState(false)
  const narrow = useNarrowScreen()
  const runs = useRunsNeedingYou().data
  const button = needYouButton(runs)
  if (!button || !runs) return null

  return (
    <div
      // Has the header positioned, for the list to be placed against: see index.css.
      className={narrow ? 'phone-sessions-menu' : undefined}
      style={{ position: narrow ? undefined : 'relative', flexShrink: 0 }}
    >
      <button
        aria-expanded={open}
        aria-label={button.label}
        onClick={() => setOpen(!open)}
        style={{ whiteSpace: 'nowrap' }}
      >
        {button.text}
      </button>
      {open && (
        <section
          aria-label="Runs that need you"
          className={narrow ? 'popover phone-sessions' : 'popover'}
          style={{
            position: 'absolute',
            top: 'calc(100% + 4px)',
            ...(narrow ? { left: 8, right: 8 } : { left: 0, width: '24rem', maxWidth: '90vw' }),
            zIndex: LAYERS.sessionsMenu,
            maxHeight: '70vh',
            overflowY: 'auto',
            overflowWrap: 'anywhere',
            padding: '0.75rem',
          }}
        >
          <header style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
            <h2 style={{ fontSize: '1rem', margin: 0 }}>Runs that need you</h2>
            <button onClick={() => setOpen(false)}>Close</button>
          </header>
          <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
            {needYouRows(runs).map((row) => (
              <li key={row.runId} style={{ marginTop: 12 }}>
                <button
                  style={{ display: 'grid', gap: 2, width: '100%', textAlign: 'left' }}
                  onClick={() => {
                    setOpen(false)
                    openRunDrawer(row.runId)
                  }}
                >
                  <strong>{row.taskTitle}</strong>
                  <small>
                    {row.workflowName} · {row.stateLabel}
                  </small>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
