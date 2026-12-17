import { useId, useState, type ReactNode } from 'react'
import { Icon, type IconName } from '../icons'

/**
 * The heading of a part of the Task panel that folds: one full-width button in an `h3`, with an
 * icon, the part's name, a short `summary` of what is in it and a chevron.
 */
export function FoldHeading({
  icon,
  name,
  summary,
  open,
  onToggle,
  controls,
}: {
  icon: IconName
  name: string
  summary: ReactNode
  open: boolean
  onToggle: () => void
  /** The id of the `FoldContent` it shows and hides. */
  controls: string
}) {
  return (
    <h3 className="fold-heading">
      <button
        type="button"
        className="fold-toggle"
        aria-expanded={open}
        aria-controls={controls}
        onClick={onToggle}
      >
        <Icon name={icon} />
        <span className="fold-name">{name}</span>{' '}
        <span className="fold-summary">{summary}</span>
        <Icon name="chevronDown" className="fold-chevron" />
      </button>
    </h3>
  )
}

/**
 * What a fold shows and hides. Folded, it stays mounted, so that nothing typed in it is lost, and
 * is out of reach of the eye, the keyboard and assistive technology.
 */
export function FoldContent({
  id,
  open,
  children,
}: {
  id: string
  open: boolean
  children: ReactNode
}) {
  return (
    <div id={id} className="fold" data-open={open || undefined} inert={!open}>
      <div className="fold-clip">
        <div className="fold-content">{children}</div>
      </div>
    </div>
  )
}

/**
 * A part of the Task panel as one row that folds. Whether it is open `openAtFirst` is decided once,
 * when the panel opens: after that only the user folds it. `always` shows under it, folded or not.
 */
export function FoldRow({
  label,
  icon,
  name,
  summary,
  openAtFirst = false,
  notice,
  always,
  children,
}: {
  /** The section's accessible name. */
  label: string
  icon: IconName
  name: string
  summary: string
  openAtFirst?: boolean
  /** Right under the row, over what it folds, and always in view. */
  notice?: ReactNode
  always?: ReactNode
  children: ReactNode
}) {
  const [open, setOpen] = useState(openAtFirst)
  const id = useId()
  return (
    <section aria-label={label} className="fold-row">
      <FoldHeading
        icon={icon}
        name={name}
        summary={summary}
        open={open}
        onToggle={() => setOpen(!open)}
        controls={id}
      />
      {notice}
      <FoldContent id={id} open={open}>
        {children}
      </FoldContent>
      {always}
    </section>
  )
}
