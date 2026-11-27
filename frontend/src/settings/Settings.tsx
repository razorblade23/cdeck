import { useState } from 'react'
import { useNarrowScreen } from '../layout'
import type { Project } from '../projects/api'
import { useSetStarterSkill, useSkillListing, useStarterSkills, type Skill } from './api'

/**
 * The Settings page: the skills Claude Code lists, globally and for each of these Projects, each
 * to be switched on or off as a Starter skill. `onClose` goes back to the board.
 */
export function Settings({ projects, onClose }: { projects: Project[]; onClose: () => void }) {
  const narrow = useNarrowScreen()
  return (
    // In the phone layout, controls big enough to tap.
    <div className={narrow ? 'phone-column' : undefined} style={{ maxWidth: '40rem' }}>
      <h1>Settings</h1>
      <button onClick={onClose}>Back to board</button>
      <p>
        Switch on the Claude Code skills you want as Starter skills. They are listed by Claude Code
        as you open each section.
      </p>
      <section aria-labelledby="global-skills">
        <h2 id="global-skills">Global</h2>
        <SkillList projectId={null} />
      </section>
      <h2>Projects</h2>
      {projects.length === 0 && <p>No Projects.</p>}
      {projects.map((p) => (
        <ProjectSkills key={p.id} project={p} />
      ))}
    </div>
  )
}

/** A Project's section, whose skills are listed only while it is expanded. */
function ProjectSkills({ project }: { project: Project }) {
  const [open, setOpen] = useState(false)
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary style={{ cursor: 'pointer', padding: '0.5rem 0', overflowWrap: 'anywhere' }}>
        {project.name}
      </summary>
      {open && <SkillList projectId={project.id} />}
    </details>
  )
}

/**
 * The skills of one section. A Starter skill that Claude Code no longer lists comes first, marked
 * as missing. While the listing is under way, or after it failed, the Starter skills show alone.
 */
function SkillList({ projectId }: { projectId: number | null }) {
  const listing = useSkillListing(projectId)
  const saved = useStarterSkills()
  const on = new Set(saved.data?.filter((s) => s.project_id === projectId).map((s) => s.name))
  const listed: Skill[] | undefined = listing.data
  const listedNames = new Set(listed?.map((s) => s.name))
  const unlisted = [...on].filter((name) => !listedNames.has(name))
  const rows = [
    ...unlisted.map((name) => ({ name, description: '', missing: listed !== undefined })),
    ...(listed ?? []).map((skill) => ({ ...skill, missing: false })),
  ]

  return (
    <>
      {listing.isPending && <p role="status">Asking Claude Code for its skills…</p>}
      {listing.error && (
        <p role="alert" style={{ color: 'crimson', overflowWrap: 'anywhere' }}>
          Could not list the skills: {listing.error.message}
        </p>
      )}
      {saved.error && (
        <p role="alert" style={{ color: 'crimson' }}>
          Could not load the Starter skills: {saved.error.message}
        </p>
      )}
      {/* Not before it is known which are on, so that none is shown as off for want of that. */}
      {saved.data && (
        <>
          {listed && rows.length === 0 && (
            <p>
              {projectId === null
                ? 'Claude Code lists no skills.'
                : 'Claude Code lists no skills of this Project’s own.'}
            </p>
          )}
          <ul style={{ listStyle: 'none', padding: 0, display: 'grid', gap: '1rem' }}>
            {rows.map((row) => (
              <SkillRow key={row.name} projectId={projectId} on={on.has(row.name)} {...row} />
            ))}
          </ul>
        </>
      )}
    </>
  )
}

function SkillRow(props: {
  projectId: number | null
  name: string
  description: string
  on: boolean
  missing: boolean
}) {
  const set = useSetStarterSkill()
  return (
    <li style={{ overflowWrap: 'anywhere' }}>
      <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
        <input
          type="checkbox"
          checked={props.on}
          disabled={set.isPending}
          onChange={(e) =>
            set.mutate({ project_id: props.projectId, name: props.name, on: e.target.checked })
          }
        />
        <span style={{ minWidth: 0 }}>{props.name}</span>
      </label>
      {props.missing && (
        <small style={{ display: 'block' }}>
          <strong>Missing</strong>: Claude Code no longer lists it.
        </small>
      )}
      {props.description && (
        <small
          title={props.description}
          style={{
            display: '-webkit-box',
            WebkitBoxOrient: 'vertical',
            WebkitLineClamp: 2,
            overflow: 'hidden',
            opacity: 0.7,
          }}
        >
          {props.description}
        </small>
      )}
      {set.error && (
        <p role="alert" style={{ color: 'crimson', margin: 0 }}>
          {set.error.message}
        </p>
      )}
    </li>
  )
}
