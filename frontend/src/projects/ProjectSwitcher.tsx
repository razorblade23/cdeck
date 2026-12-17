import type { CSSProperties } from 'react'
import type { Project } from './api'
import { projectColourStyle } from './colour'

/** Which Project is shown, edged in its colour. However long its name, it is cut to the room there is. */
export function ProjectSwitcher({
  projects,
  current,
  onSelect,
}: {
  projects: Project[]
  current: Project
  onSelect: (id: number) => void
}) {
  return (
    <div className="project-switcher-room">
      <select
        className="project-switcher"
        aria-label="Project"
        value={current.id}
        onChange={(e) => onSelect(Number(e.target.value))}
        style={projectColourStyle(current) as CSSProperties}
      >
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </div>
  )
}
