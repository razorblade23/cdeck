import { useLayoutEffect, useRef, type CSSProperties } from 'react'
import { duration } from '../duration'
import { Icon } from '../icons'
import { useNow } from '../useNow'
import { useProjectColourStyle } from '../projects/api'
import { CardTriggerNotes } from '../workflows/CardTriggerNotes'
import type { CardTask } from './api'
import { handOnFocus } from './intakeFocus'
import { CardLabels } from './LabelsSection'
import { CardPriority } from './CardPriority'
import { ParentCardPart } from './ParentCardPart'
import { TakeOnLine } from './TakeOnLine'
import { TaskNumber } from './TaskNumber'

/** The id of the wide layout's Cards, which its button unfolds. */
const LIST_ID = 'intake-cards'

type Props = {
  cards: CardTask[]
  /** The Task whose panel is open, if any. */
  openedTaskId: number | undefined
  onOpen: (task: CardTask) => void
  /** Open the Parent Task a Card is under. */
  onOpenParent: (task: CardTask) => void
}

/**
 * Intake at the head of the Board in the wide layout (ADR-0082): a button with the count, which
 * unfolds the Cards in place and folds them again.
 */
export function IntakeSection({
  count,
  open,
  onToggle,
  ...list
}: Props & { count: number | string; open: boolean; onToggle: () => void }) {
  return (
    <section aria-label="Intake" className="intake">
      <button
        type="button"
        className="intake-toggle"
        aria-expanded={open}
        aria-controls={open ? LIST_ID : undefined}
        onClick={onToggle}
      >
        Intake
        <span className="column-count">{count}</span>
        <Icon name="chevronDown" className="fold-chevron" />
      </button>
      {open && <IntakeList id={LIST_ID} grid {...list} />}
    </section>
  )
}

/** The Cards of Intake: in a grid in the wide layout, one under the other on the phone. */
export function IntakeList({ id, grid, cards, ...card }: Props & { id?: string; grid?: boolean }) {
  return (
    <ul id={id} className="card-list" data-grid={grid || undefined}>
      {cards.map((task) => (
        <IntakeCard key={task.id} task={task} {...card} />
      ))}
    </ul>
  )
}

/**
 * A Task you have not taken on: its title, where it came from, its age and its Labels. It has no
 * Start, Run or Move and is not dragged; you read it in its panel first.
 */
function IntakeCard({
  task,
  openedTaskId,
  onOpen,
  onOpenParent,
}: Omit<Props, 'cards'> & { task: CardTask }) {
  const projectStyle = useProjectColourStyle(task.project_id)
  const now = useNow(60_000)
  const age = duration(now - Date.parse(task.created_at))
  const card = useRef<HTMLLIElement>(null)
  useLayoutEffect(() => handOnFocus(card.current!, task.id), [task.id])
  return (
    <li
      ref={card}
      className="card intake-card"
      data-task-id={task.id}
      style={projectStyle as CSSProperties}
    >
      <button
        type="button"
        className="card-title"
        aria-current={task.id === openedTaskId || undefined}
        onClick={() => onOpen(task)}
      >
        <TaskNumber number={task.number} />
        {task.title}
      </button>
      <small className="card-part intake-source">
        {task.source && <span>{task.source}</span>}
        <span>{age} old</span>
      </small>
      <ParentCardPart task={task} onOpenParent={() => onOpenParent(task)} />
      <CardPriority task={task} />
      <div className="card-part card-runs">
        <TakeOnLine task={task} />
        <CardTriggerNotes taskId={task.id} projectId={task.project_id} />
      </div>
      <CardLabels task={task} />
    </li>
  )
}
