import { useId, useState, type CSSProperties, type ReactNode } from 'react'
import { Icon, type IconName } from '../icons'
import { useDeskKeys } from '../shortcuts'
import { moveSelection } from './deskKeys'
import { openRun, openTerminal, useRunPageId } from '../navigation'
import { useProjectColourStyle, type Project } from '../projects/api'
import { TaskNumber } from '../tasks/TaskNumber'
import { taskNumber } from '../tasks/taskNumber'
import { openTaskInCdeck } from '../tasks/taskOpening'
import { useDesk } from './api'
import { useNow } from '../useNow'
import { toggleChildren, useOpenChildren } from './openChildren'
import { toggleSection, useFoldedSections, type SectionId } from './openSections'
import {
  deskRows,
  filterDesk,
  inProgressRows,
  intakeRows,
  opensRun,
  queuedRows,
  rowsContainOpenRun,
  selectableRows,
  selectionAfterCollapse,
  selectionAfterSectionFold,
  toReviewRows,
  type ActivityKind,
  type ChildRow,
  type ChildrenToggle,
  type DeskRow,
  type IntakeRow,
  type SectionRow,
} from './deskView'

/** The sections in the order shown, which is the order of `sections`. */
const SECTION_IDS: SectionId[] = ['needs-you', 'in-progress', 'queued', 'to-review', 'intake']

/** The icon of each kind of work an Activity line describes; each moves in its own way. */
const KIND_ICONS: Record<ActivityKind, IconName> = {
  edit: 'pencil',
  run: 'terminal',
  read: 'search',
  work: 'pulse',
}

/** The Desk, home of the app: its Needs you, In progress, Queued, To review and Intake sections, which fold from their headings, and which may be filtered to a Project. */
export function Desk({
  projects,
  onOpenIntake,
}: {
  projects: Project[]
  /** Goes to a Project's Board with Intake open. */
  onOpenIntake: (projectId: number) => void
}) {
  const desk = useDesk()
  const openId = useRunPageId()
  const [projectId, setProjectId] = useState<number | null>(null)
  // A Project that has since gone (archived) is no filter at all.
  const chosen = projects.some((p) => p.id === projectId) ? projectId : null
  const shown = desk.data ? filterDesk(desk.data, chosen) : undefined
  // Read again every 15 s, for how long each item has needed you and the time of the steps that run.
  const now = useNow(15_000)
  const sections = shown
    ? [
        deskRows(shown.needs_you, now),
        inProgressRows(shown.in_progress, now),
        queuedRows(shown.in_progress, now),
        toReviewRows(shown.to_review),
        intakeRows(shown.intake),
      ]
    : []
  const expanded = useOpenChildren()
  const foldedSet = useFoldedSections()
  const folded = SECTION_IDS.map((id) => foldedSet.has(id))
  const keyed = selectableRows(sections, expanded, folded)
  const [selected, setSelected] = useState<string | null>(null)
  const toggle = (runId: number) => {
    if (expanded.has(runId)) {
      const key = selectionAfterCollapse(sections, selected, runId)
      setSelected(key)
      if (key !== selected) focusRow(key)
    }
    toggleChildren(runId)
  }
  const toggleFold = (id: SectionId) => {
    const index = SECTION_IDS.indexOf(id)
    if (!foldedSet.has(id) && sections.length > 0) {
      const key = selectionAfterSectionFold(sections, folded, index, selected, expanded)
      setSelected(key)
      if (key !== selected) focusRow(key)
    }
    toggleSection(id)
  }
  useDeskKeys((action) => {
    if (action.type === 'move') {
      const key = moveSelection(keyed.map((row) => row.key), selected, action.delta)
      setSelected(key)
      focusRow(key)?.scrollIntoView({ block: 'nearest' })
    }
    if (action.type === 'open') {
      const row = keyed.find((candidate) => candidate.key === selected)
      if (!row) return
      if ('opens' in row) open(row.opens, onOpenIntake)
      else toggle(row.togglesChildrenOf)
    }
  })
  const list = { openId, selected, expanded, onToggle: toggle, onFold: toggleFold, onOpenIntake }
  const fold = (id: SectionId) => ({ id, folded: foldedSet.has(id) })

  return (
    <div className="desk">
      <div className="desk-head">
        <h1>Desk</h1>
        <label className="desk-filter">
          <span className="muted">Project</span>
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
      </div>
      <DeskSection {...fold('needs-you')} title="Needs you" rows={sections[0]} empty="Nothing needs you." urgent {...list}>
        {desk.isPending && <p className="desk-empty">Loading…</p>}
        {desk.isError && !desk.data && <p role="alert">{desk.error.message}</p>}
      </DeskSection>
      <DeskSection {...fold('in-progress')} title="In progress" rows={sections[1]} empty="Nothing in progress." {...list} />
      <DeskSection {...fold('queued')} title="Queued" rows={sections[2]} empty="Nothing queued." {...list} />
      <DeskSection {...fold('to-review')} title="To review" rows={sections[3]} empty="Nothing to review." {...list} />
      {/* Last, and only while a Project has something in it: no work waits on it (ADR-0082). */}
      {sections[4] && sections[4].length > 0 && (
        <DeskSection {...fold('intake')} title="Intake" rows={sections[4]} {...list} />
      )}
    </div>
  )
}

/** Gives the focus to the row or toggle with this key, so that Enter presses the selected one and not the last one pressed. */
function focusRow(key: string | null) {
  const row = document.querySelector<HTMLElement>(`[data-row-key="${key}"]`)
  row?.focus({ preventScroll: true })
  return row
}

function open(opens: SectionRow['opens'], onOpenIntake: (projectId: number) => void) {
  if (opens.to === 'intake') return onOpenIntake(opens.projectId)
  return opens.to === 'run' ? openRun(opens.runId) : openTerminal(opens.taskId)
}

/** One section of the Desk: its heading with the number of its items, then the items or a line saying there are none. */
function DeskSection({
  id,
  folded,
  onFold,
  title,
  rows,
  empty,
  urgent = false,
  openId,
  selected,
  expanded,
  onToggle,
  onOpenIntake,
  children,
}: {
  id: SectionId
  /** Its rows are hidden; its heading and count stay. */
  folded: boolean
  onFold: (id: SectionId) => void
  title: string
  /** Undefined until the Desk is read. */
  rows: SectionRow[] | undefined
  /** What it says with no items; absent for a section that is not shown then. */
  empty?: string
  /** Its count stands out while it has items, as Needs you's does. */
  urgent?: boolean
  openId: number | null
  selected: string | null
  /** The Parent Runs whose Child Runs are shown. */
  expanded: ReadonlySet<number>
  onToggle: (runId: number) => void
  onOpenIntake: (projectId: number) => void
  children?: ReactNode
}) {
  const listId = useId()
  const containsOpen = folded && rows !== undefined && rowsContainOpenRun(rows, openId)
  return (
    <section className="desk-section" aria-label={title}>
      <h2>
        <button
          type="button"
          className="desk-section-toggle"
          aria-expanded={!folded}
          aria-controls={!folded && rows && rows.length > 0 ? listId : undefined}
          data-contains-open={containsOpen ? 'true' : undefined}
          onClick={() => onFold(id)}
        >
          <Icon name="chevronRight" className="desk-section-chevron" />
          {title}
          {rows && rows.length > 0 && (
            <span className="desk-count" data-urgent={urgent ? 'true' : undefined}>
              {rows.length}
            </span>
          )}
          {containsOpen && <span className="sr-only">, contains the open Run</span>}
        </button>
      </h2>
      {children}
      {!folded && rows?.length === 0 && <p className="desk-empty">{empty}</p>}
      {!folded && rows && rows.length > 0 && (
        <ul id={listId} className="desk-rows">
          {rows.map((row) =>
            'count' in row ? (
              <IntakeItem key={row.key} row={row} selected={selected} onOpen={onOpenIntake} />
            ) : (
              <DeskItem
                key={row.key}
                row={row}
                {...{ openId, selected, expanded, onToggle, onOpenIntake }}
              />
            ),
          )}
        </ul>
      )}
    </section>
  )
}

/** A Project with Tasks in Intake: its name and how many, which opens them on its Board. */
function IntakeItem({
  row,
  selected,
  onOpen,
}: {
  row: IntakeRow
  selected: string | null
  onOpen: (projectId: number) => void
}) {
  return (
    <li>
      <div className="desk-item">
        <button
          type="button"
          className="desk-row desk-intake"
          data-row-key={row.key}
          data-selected={row.key === selected ? 'true' : undefined}
          onClick={() => onOpen(row.projectId)}
        >
          <span className="desk-row-meta">
            <span className="desk-meta-parts">
              <span>
                <DeskProject projectId={row.projectId} name={row.projectName} />
              </span>
              <span>
                {row.count}
                <span className="sr-only">{row.count === 1 ? ' Task' : ' Tasks'} in Intake</span>
              </span>
            </span>
          </span>
        </button>
      </div>
    </li>
  )
}

/** An item of a section: its row, then, of a Parent Run, the toggle and the Child Runs it shows. */
function DeskItem({
  row,
  openId,
  selected,
  expanded,
  onToggle,
  onOpenIntake,
}: {
  row: DeskRow
  openId: number | null
  selected: string | null
  expanded: ReadonlySet<number>
  onToggle: (runId: number) => void
  onOpenIntake: (projectId: number) => void
}) {
  const listId = useId()
  const showsChildren = row.childrenToggle !== null && expanded.has(row.childrenToggle.runId)
  return (
    <li>
      <ItemRow row={row} openId={openId} selected={selected} onOpenIntake={onOpenIntake}>
        <span className="desk-row-title">{row.taskTitle}</span>
        <RowMeta
          lead={
            <DeskProject projectId={row.projectId} name={row.projectName} />
          }
          row={row}
        />
        <WaitingLine waiting={row.waiting} />
        {row.reason && (
          <span className="desk-status desk-reason">
            <Icon name="alert" className="desk-status-icon" />
            <span>{row.reason}</span>
          </span>
        )}
        {row.activity && (
          <span className="desk-status desk-activity" title={row.activity.age}>
            <Icon
              name={KIND_ICONS[row.activity.kind]}
              className={`desk-status-icon desk-activity-${row.activity.kind}`}
            />
            <span>{row.activity.line}</span>
          </span>
        )}
      </ItemRow>
      {row.childrenToggle && (
        <ChildrenToggleButton
          toggle={row.childrenToggle}
          parentTitle={row.taskTitle}
          expanded={showsChildren}
          containsOpen={!showsChildren && row.children.some((child) => opensRun(child.opens, openId))}
          selected={row.childrenToggle.key === selected}
          listId={listId}
          onToggle={onToggle}
        />
      )}
      {showsChildren && (
        <ul id={listId} className="desk-rows desk-children" aria-label={`Child Runs of ${row.taskTitle}`}>
          {row.children.map((child) => (
            <li key={child.key}>
              <ItemRow row={child} openId={openId} selected={selected} onOpenIntake={onOpenIntake}>
                <span className="desk-row-title">{child.taskTitle}</span>
                <RowMeta lead="Child Run" row={child} />
                <WaitingLine waiting={child.waiting} />
              </ItemRow>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

/**
 * Under a Parent Run's row: how many Child Runs it has and in which states, the same whether they
 * are shown or not. Pressing it shows or hides them. While it hides the open Run it is marked as
 * that Run's row would be.
 */
function ChildrenToggleButton({
  toggle,
  parentTitle,
  expanded,
  containsOpen,
  selected,
  listId,
  onToggle,
}: {
  toggle: ChildrenToggle
  parentTitle: string
  expanded: boolean
  containsOpen: boolean
  selected: boolean
  listId: string
  onToggle: (runId: number) => void
}) {
  return (
    <button
      type="button"
      className="desk-children-toggle"
      aria-expanded={expanded}
      aria-controls={expanded ? listId : undefined}
      data-contains-open={containsOpen ? 'true' : undefined}
      data-row-key={toggle.key}
      data-selected={selected ? 'true' : undefined}
      onClick={() => onToggle(toggle.runId)}
    >
      <Icon name="chevronRight" className="desk-children-chevron" />
      <span className="desk-row-meta">
        <span className="desk-meta-parts">
          <span>{toggle.count}</span>
          {toggle.states.map((state) => (
            <span key={state.label}>
              <span className="desk-state" data-tone={state.tone}>
                {state.count} {state.label}
              </span>
            </span>
          ))}
        </span>
        <span className="sr-only">
          {` of ${parentTitle}${containsOpen ? ', contains the open Run' : ''}`}
        </span>
      </span>
    </button>
  )
}

/**
 * An item or a Child Run: the button that opens its Run or Terminal, and in its top right corner
 * the number that opens its Task. They lie side by side in the page, as a button can't hold a button.
 */
function ItemRow({
  row,
  openId,
  selected,
  onOpenIntake,
  children,
}: {
  row: DeskRow | ChildRow
  openId: number | null
  selected: string | null
  onOpenIntake: (projectId: number) => void
  children: ReactNode
}) {
  return (
    <div className="desk-item">
      <button
        className="desk-row"
        data-tone={row.tone}
        aria-current={opensRun(row.opens, openId) ? 'true' : undefined}
        data-row-key={row.key}
        data-selected={row.key === selected ? 'true' : undefined}
        onClick={() => open(row.opens, onOpenIntake)}
      >
        {children}
      </button>
      <button
        type="button"
        className="desk-task"
        aria-label={`Open ${taskNumber(row.taskNumber)} ${row.taskTitle}`}
        title="Open Task"
        onClick={() => openTaskInCdeck({ projectId: row.projectId, taskId: row.taskId })}
      >
        <TaskNumber number={row.taskNumber} />
      </button>
    </div>
  )
}

/** The line under a row's title: what leads it, then the state in its tone, then the details. */
/** A Project's name after a dot in its colour, which is read once the Projects are loaded. */
function DeskProject({ projectId, name }: { projectId: number; name: string }) {
  const style = useProjectColourStyle(projectId)
  return (
    <span className="desk-project" style={style as CSSProperties}>
      {name}
    </span>
  )
}

/** What a Queued Run or Child Run waits for, on a line of its own; nothing for any other. */
function WaitingLine({ waiting }: { waiting: string | null }) {
  if (!waiting) return null
  return (
    <span className="desk-status desk-waiting">
      <Icon name="hourglass" className="desk-status-icon" />
      <span>{waiting}</span>
    </span>
  )
}

function RowMeta({ lead, row }: { lead: ReactNode; row: DeskRow | ChildRow }) {
  const time = 'time' in row ? row.time : undefined
  const since = 'since' in row ? row.since : undefined
  const parts = [
    lead,
    <span key="state" className="desk-state">{row.stateLabel}</span>,
    // Straight after the state, so that it reads as that state's age.
    ...(since ? [<time key="since" className="time-since" dateTime={since.at}>{since.ago}</time>] : []),
    ...row.details,
    ...(time ? [<span key="time" className="time-used">{time.used}</span>] : []),
    // Near the limit, the time left in amber, in words.
    ...(time?.nearLeft ? [<span key="left" className="time-near">{time.nearLeft}</span>] : []),
  ]
  return (
    <span className="desk-row-meta">
      <span className="desk-meta-parts">
        {parts.map((part, i) => (
          <span key={i}>{part}</span>
        ))}
      </span>
    </span>
  )
}
