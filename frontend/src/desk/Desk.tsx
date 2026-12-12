import { useState } from 'react'
import { openRun, openTerminal } from '../navigation'
import type { Project } from '../projects/api'
import { useDesk } from './api'
import { deskRows, filterByProject } from './deskView'

/** The Desk, home of the app: so far its Needs you section, which may be filtered to a Project. */
export function Desk({ projects }: { projects: Project[] }) {
  const desk = useDesk()
  const [projectId, setProjectId] = useState<number | null>(null)
  // A Project that has since gone (archived) is no filter at all.
  const chosen = projects.some((p) => p.id === projectId) ? projectId : null
  const items = desk.data ? filterByProject(desk.data.needs_you, chosen) : undefined

  return (
    <>
      <h1>Desk</h1>
      <label style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}>
        Project
        <select
          aria-label="Filter by Project"
          value={chosen ?? ''}
          onChange={(e) => setProjectId(e.target.value === '' ? null : Number(e.target.value))}
        >
          <option value="">All Projects</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <section aria-label="Needs you">
        <h2>Needs you</h2>
        {desk.isPending && <p>Loading…</p>}
        {desk.isError && !desk.data && <p role="alert">{desk.error.message}</p>}
        {items?.length === 0 && <p>Nothing needs you.</p>}
        <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {items &&
            deskRows(items).map((row) => (
              <li key={row.key} style={{ marginTop: 12 }}>
                <button
                  style={{ display: 'grid', gap: 2, width: '100%', textAlign: 'left' }}
                  onClick={() =>
                    row.opens.to === 'run' ? openRun(row.opens.runId) : openTerminal(row.opens.taskId)
                  }
                >
                  <strong>{row.taskTitle}</strong>
                  <small>
                    {row.projectName} · {row.stateLabel}
                    {row.details.map((detail) => ` · ${detail}`).join('')}
                  </small>
                </button>
              </li>
            ))}
        </ul>
      </section>
    </>
  )
}
