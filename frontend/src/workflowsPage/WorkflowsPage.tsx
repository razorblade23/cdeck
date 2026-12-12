import { useEffect, useState, type ReactNode } from 'react'
import { BOARD_PATH, navigate } from '../navigation'
import { useNarrowScreen } from '../layout'
import { BottomTabs } from '../BottomTabs'
import { mayLeave } from '../leaveGuard'
import { useProjects } from '../projects/api'
import { pickProject, readLastProjectId, rememberProject } from '../projects/lastProject'
import { projectColourStyle } from '../projects/colour'
import { QueueTab } from './QueueTab'
import { RunsTab } from './RunsTab'
import { WorkflowsTab } from './WorkflowsTab'

type Tab = 'runs' | 'queue' | 'workflows'

/** Each tab, in the order shown; `perProject` ones follow the Project picker, which they show. */
const TABS: { key: Tab; label: string; perProject: boolean }[] = [
  { key: 'runs', label: 'Runs', perProject: true },
  { key: 'queue', label: 'Queue', perProject: true },
  { key: 'workflows', label: 'Workflows', perProject: false },
]

/**
 * The Workflows page: its tabs, the Project picker for those that cover one Project, and the tab
 * open. Each tab is a component of its own, which is given the Project's id where it needs one.
 */
export function WorkflowsPage() {
  const narrow = useNarrowScreen()
  const projects = useProjects()
  const [tab, setTab] = useState<Tab>('runs')
  const [lastId, setLastId] = useState<number | null>(readLastProjectId)
  const list = projects.data ?? []
  const current = pickProject(list, lastId)

  useEffect(() => {
    if (current) rememberProject(current.id)
  }, [current])

  const perProject = TABS.find((t) => t.key === tab)?.perProject ?? false

  let body: ReactNode
  if (projects.isPending) body = <p>Loading…</p>
  else if (!projects.data) body = <p role="alert">Backend unreachable.</p>
  else if (tab === 'workflows') body = <WorkflowsTab />
  else if (!current) body = <p>There are no Projects yet.</p>
  else if (tab === 'runs') body = <RunsTab key={current.id} projectId={current.id} />
  else body = <QueueTab key={current.id} projectId={current.id} />

  return (
    <>
      <header
        className="app-header"
        style={{
          display: 'flex',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: narrow ? '0.5rem' : '1rem',
          padding: narrow ? '0.5rem 0.75rem' : '0.75rem 2rem',
        }}
      >
        <button onClick={() => navigate(BOARD_PATH)}>← Board</button>
        <strong>Workflows</strong>
        {perProject && current && (
          <select
            className="project-switcher"
            aria-label="Project"
            value={current.id}
            onChange={(e) => setLastId(Number(e.target.value))}
            style={{
              ...projectColourStyle(current.id),
              textOverflow: 'ellipsis',
              ...(narrow ? { flex: '1 1 0', minWidth: 0 } : { maxWidth: '100%' }),
            }}
          >
            {list.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        )}
      </header>
      <main
        className={narrow ? 'has-bottom-tabs' : undefined}
        style={narrow ? { padding: '0.75rem', overflowWrap: 'anywhere' } : { padding: '2rem' }}
      >
        <div
          role="tablist"
          aria-label="Workflows"
          className={narrow ? 'tab-bar segmented' : 'tab-bar'}
        >
          {TABS.map((t) => (
            <button
              key={t.key}
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => {
                if (t.key !== tab && mayLeave()) setTab(t.key)
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div role="tabpanel">{body}</div>
      </main>
      <BottomTabs onSelect={navigate} />
    </>
  )
}
