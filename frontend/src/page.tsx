import type { CSSProperties, ReactNode } from 'react'
import { IconButton } from './IconButton'
import { Icon, type IconName } from './icons'
import { useProjectColourStyle } from './projects/api'

/**
 * The parts the app's form pages are built from (New project, Edit project, Settings), styled in
 * index.css to match the Desk and the Board: a heading with the way back, panels of fields, and
 * notices.
 */

/** A page's own column, which rises into place as it opens. */
export function Page({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className="page" data-wide={wide || undefined}>
      {children}
    </div>
  )
}

/** A page's heading, after the way back if there is one, with anything else beside it. */
export function PageHead({
  title,
  back,
  children,
}: {
  title: ReactNode
  /** What the back arrow does, and its name. None on a page with no way back, as on first run. */
  back?: { label: string; onClick: () => void }
  children?: ReactNode
}) {
  return (
    <div className="page-head">
      {back && <IconButton icon="arrowLeft" label={back.label} onClick={back.onClick} />}
      <h1>{title}</h1>
      {children}
    </div>
  )
}

/** A panel of a page: its heading with an icon, what it is for, then its contents. */
export function Panel({
  id,
  icon,
  title,
  description,
  children,
}: {
  /** The heading's id, which names the panel. */
  id: string
  icon: IconName
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
}) {
  return (
    <section className="panel" aria-labelledby={id}>
      <div className="panel-head">
        <h2 id={id}>
          <Icon name={icon} className="panel-icon" />
          {title}
        </h2>
        {description && <p className="panel-description">{description}</p>}
      </div>
      {children}
    </section>
  )
}

/** A notice in its tone's colour, led by an icon. */
export function Callout({
  tone,
  role,
  children,
}: {
  tone: 'warning' | 'danger'
  role?: 'status' | 'alert'
  children: ReactNode
}) {
  return (
    <div className="callout" data-tone={tone} role={role}>
      <Icon name="alert" className="callout-icon" />
      <div>{children}</div>
    </div>
  )
}

/**
 * A button of a Terminal's or the Focus view's bar: its icon and its label, or in the phone
 * layout its icon alone, which names itself in a tooltip.
 */
export function BarButton({
  icon,
  label,
  narrow,
  disabled,
  onClick,
}: {
  icon: IconName
  label: string
  narrow: boolean
  disabled?: boolean
  onClick: () => void
}) {
  if (narrow) return <IconButton icon={icon} label={label} disabled={disabled} onClick={onClick} />
  return (
    <button type="button" className="bar-button" disabled={disabled} onClick={onClick}>
      <Icon name={icon} />
      {label}
    </button>
  )
}

/**
 * A Task's title in a bar, after its Project's name and colour when the Project is known, each cut
 * short to one line. In the phone layout the Project's name is a line of its own above the title.
 */
export function BarTitle({
  title,
  project,
}: {
  title: string
  project?: { id: number; name: string } | null
}) {
  return (
    <h1 className="bar-title" title={title}>
      {project && (
        <>
          <ProjectTag projectId={project.id} name={project.name} />
          <Icon name="chevronRight" className="bar-sep" />
          <span className="sr-only"> · </span>
        </>
      )}
      <span className="bar-task">{title}</span>
    </h1>
  )
}

/** A Project's name after a dot in its colour, as on the Desk, ending in an ellipsis if cut short. */
export function ProjectTag({ projectId, name }: { projectId: number; name: string }) {
  const style = useProjectColourStyle(projectId)
  return (
    <span className="desk-project bar-project" style={style as CSSProperties}>
      <span className="bar-project-name">{name}</span>
    </span>
  )
}
