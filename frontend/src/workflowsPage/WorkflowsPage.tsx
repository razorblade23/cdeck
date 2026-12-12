import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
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
  if (projects.isPending) body = <p className="workflows-status">Loading…</p>
  else if (!projects.data) {
    body = (
      <p className="workflows-status" role="alert">
        Backend unreachable.
      </p>
    )
  } else if (tab === 'workflows') body = <WorkflowsTab />
  else if (!current) body = <p className="workflows-status">There are no Projects yet.</p>
  else if (tab === 'runs') body = <RunsTab key={current.id} projectId={current.id} />
  else body = <QueueTab key={current.id} projectId={current.id} />

  return (
    <>
      <header className="app-header workflows-header" data-phone={narrow || undefined}>
        <button onClick={() => navigate(BOARD_PATH)}>← Board</button>
        <h1 className="workflows-title">Workflows</h1>
        {perProject && current && (
          <select
            className="project-switcher"
            aria-label="Project"
            value={current.id}
            onChange={(e) => setLastId(Number(e.target.value))}
            style={projectColourStyle(current.id) as CSSProperties}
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
        className={narrow ? 'workflows-main has-bottom-tabs' : 'workflows-main'}
        data-phone={narrow || undefined}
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
