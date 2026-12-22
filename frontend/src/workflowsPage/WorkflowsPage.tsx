import { useState, type ReactNode } from 'react'
import { BOARD_PATH, navigate } from '../navigation'
import { useNarrowScreen } from '../layout'
import { mayLeave } from '../leaveGuard'
import { Icon } from '../icons'
import type { Project, useProjects } from '../projects/api'
import { ProjectSwitcher } from '../projects/ProjectSwitcher'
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
 * The Workflows page: its tabs, the Project switcher for those that cover one Project, and the tab
 * open. Each tab is a component of its own, which is given the Project's id where it needs one. The
 * Project is the app's, so that the Board shows the same one. In the phone layout the title and the
 * switcher are in a header of the page's own, and in the wide one they head the page, under the
 * header all pages share.
 */
export function WorkflowsPage({
  projects,
  current,
  onSelectProject,
}: {
  projects: ReturnType<typeof useProjects>
  current: Project | null
  onSelectProject: (id: number) => void
}) {
  const narrow = useNarrowScreen()
  const [tab, setTab] = useState<Tab>('runs')
  const perProject = TABS.find((t) => t.key === tab)?.perProject ?? false

  let body: ReactNode
  if (projects.isPending) body = <p className="workflows-status">Loading…</p>
  else if (!projects.data) {
    body = (
      <p className="workflows-status" role="alert">
        Backend unreachable.
      </p>
    )
  } else if (tab === 'workflows') body = <WorkflowsTab currentProject={current?.name ?? null} />
  else if (!current) body = <p className="workflows-status">There are no Projects yet.</p>
  else if (tab === 'runs') body = <RunsTab key={current.id} projectId={current.id} />
  else body = <QueueTab key={current.id} projectId={current.id} />

  const switcher = perProject && projects.data && current && (
    <ProjectSwitcher projects={projects.data} current={current} onSelect={onSelectProject} />
  )

  return (
    <>
      {narrow && (
        <header className="app-header" data-layout="phone">
          <button className="with-icon" onClick={() => navigate(BOARD_PATH)}>
            <Icon name="arrowLeft" />
            Board
          </button>
          <h1 className="workflows-title">Workflows</h1>
          {switcher}
        </header>
      )}
      <main
        className={narrow ? 'workflows-main has-bottom-tabs' : 'workflows-main'}
        data-phone={narrow || undefined}
      >
        {!narrow && (
          <div className="workflows-head">
            <h1>Workflows</h1>
            {switcher}
          </div>
        )}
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
    </>
  )
}
