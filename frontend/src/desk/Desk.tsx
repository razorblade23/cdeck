import { useState } from 'react'
import { openRun, openTerminal, useRunPageId } from '../navigation'
import type { Project } from '../projects/api'
import { useDesk } from './api'
import { deskRows, filterDesk, inProgressRows, opensRun, toReviewRows, type ChildRow, type DeskRow } from './deskView'

/** The Desk, home of the app: its Needs you, In progress and To review sections, which may be filtered to a Project. */
export function Desk({ projects }: { projects: Project[] }) {
  const desk = useDesk()
  const openId = useRunPageId()
  const [projectId, setProjectId] = useState<number | null>(null)
  // A Project that has since gone (archived) is no filter at all.
  const chosen = projects.some((p) => p.id === projectId) ? projectId : null
  const shown = desk.data ? filterDesk(desk.data, chosen) : undefined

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
        {shown?.needs_you.length === 0 && <p>Nothing needs you.</p>}
        <RowList openId={openId} rows={shown ? deskRows(shown.needs_you) : []} />
      </section>
      <section aria-label="In progress">
        <h2>In progress</h2>
        {shown?.in_progress.length === 0 && <p>Nothing in progress.</p>}
        <RowList openId={openId} rows={shown ? inProgressRows(shown.in_progress) : []} />
      </section>
      <section aria-label="To review">
        <h2>To review</h2>
        {shown?.to_review.length === 0 && <p>Nothing to review.</p>}
        <RowList openId={openId} rows={shown ? toReviewRows(shown.to_review) : []} />
      </section>
    </>
  )
}

type Row = DeskRow & { children?: ChildRow[] }

function open(opens: DeskRow['opens']) {
  return opens.to === 'run' ? openRun(opens.runId) : openTerminal(opens.taskId)
}

function RowList({ rows, openId }: { rows: Row[]; openId: number | null }) {
  return (
    <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
      {rows.map((row) => (
        <li key={row.key} style={{ marginTop: 12 }}>
          <button
            style={{ display: 'grid', gap: 2, width: '100%', textAlign: 'left' }}
            aria-current={opensRun(row.opens, openId) ? 'true' : undefined}
            onClick={() => open(row.opens)}
          >
            <strong>{row.taskTitle}</strong>
            <small>
              {row.projectName} · {row.stateLabel}
              {row.details.map((detail) => ` · ${detail}`).join('')}
            </small>
          </button>
          {row.children && row.children.length > 0 && (
            <ul style={{ listStyle: 'none', paddingLeft: 24, margin: 0 }}>
              {row.children.map((child) => (
                <li key={child.key} style={{ marginTop: 6 }}>
                  <button
                    style={{ display: 'grid', gap: 2, width: '100%', textAlign: 'left' }}
                    aria-current={opensRun(child.opens, openId) ? 'true' : undefined}
                    onClick={() => open(child.opens)}
                  >
                    <span>{child.taskTitle}</span>
                    <small>
                      Child Run · {child.stateLabel}
                      {child.details.map((detail) => ` · ${detail}`).join('')}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  )
}
