import {
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FocusEvent,
  type RefObject,
} from 'react'
import { useDesk } from '../desk/api'
import { Icon } from '../icons'
import { useNarrowScreen } from '../layout'
import { openRun, openTerminal } from '../navigation'
import { useRunSummaries } from '../workflows/api'
import { useBoard, type CardTask } from './api'
import {
  carryKeys,
  filterGroups,
  groupLayers,
  groupTasks,
  heldUp,
  layerTasks,
  linePath,
  mapGroups,
  mapItem,
  mapLines,
  mapTasks,
  tasksByNumber,
  workOf,
  type MapGroup,
  type MapItem,
  type MapLine,
  type NamedOnMap,
} from './blockedMap'
import { TaskNumber } from './TaskNumber'

/** What every item of the map is given, whichever form it is in. */
type ItemContext = {
  itemOf: (task: CardTask) => MapItem
  /** The Task a number in cdeck's words names. */
  taskOfNumber: (number: number) => NamedOnMap | undefined
  openedTaskId: number | undefined
  onOpenTask: (taskId: number) => void
  phone: boolean
}

const NO_GROUPS: MapGroup<CardTask>[] = []

/**
 * The Blocked view of the Board: a map, for reading only, of every Blocked Task of the Project and
 * what blocks it, with what to do next. From left to right in a wide window, with a line from each
 * blocker, and as one indented column in the phone layout. Mounted only while it is chosen, so the
 * board is read with its Child Tasks only then.
 */
export function BlockedMap(props: {
  projectId: number
  labelFilter: string[]
  openedTaskId: number | undefined
  onOpenTask: (taskId: number) => void
  /** Kept mounted out of sight, while a Task fills the page. */
  hidden: boolean
}) {
  const { projectId, openedTaskId, onOpenTask } = props
  const board = useBoard(projectId, false, true)
  // What stands in while it is first read lacks the Child Tasks without a Card.
  const data = board.isPlaceholderData ? undefined : board.data
  const runs = useRunSummaries(projectId)
  const desk = useDesk()
  const narrow = useNarrowScreen()

  const map = useMemo(() => {
    if (!data) return null
    const tasks = mapTasks<CardTask>(data, projectId)
    const needsYou = runs.data ? (desk.data?.needs_you ?? []) : []
    return {
      groups: mapGroups(tasks, new Set(needsYou.map((item) => item.task_id))),
      heldUp: heldUp(tasks, mapLines(tasks)),
      byNumber: tasksByNumber(tasks),
    }
  }, [data, projectId, runs.data, desk.data])
  const groups = map?.groups ?? NO_GROUPS
  const keys = useCarriedKeys(groups, groupTasks)
  const section = useRef<HTMLElement>(null)
  const keepFocus = useKeptFocus(section)

  // Until each has answered or failed once, so that no item grows its next step as you press it.
  const reading = [runs, desk].some((query) => query.isPending && query.failureCount === 0)
  const shown = map && filterGroups(map.groups, props.labelFilter)
  const stepsUnknown = !runs.data || !desk.data

  return (
    <section
      ref={section}
      className="blocked-map"
      aria-label="Blocked Tasks"
      hidden={props.hidden}
      {...keepFocus}
    >
      {!map || !shown || reading ? (
        board.isError && !map ? (
          <p className="board-status" role="alert">
            Could not load the Blocked Tasks.
          </p>
        ) : (
          <p className="board-status">Loading…</p>
        )
      ) : map.groups.length === 0 ? (
        <p className="blocked-empty">
          No Task is Blocked. To add a blocker, open a Task and use Blocked by.
        </p>
      ) : shown.length === 0 ? (
        <p className="blocked-empty">No group has a Task with these Labels.</p>
      ) : (
        <>
          {stepsUnknown && (
            <p className="blocked-unknown" role="alert">
              Could not read the Runs, so next steps are not shown.
            </p>
          )}
          {shown.map((group, i) => {
            const context: ItemContext = {
              itemOf: (task) =>
                mapItem(
                  task,
                  runs.data && desk.data ? workOf(task.id, runs.data, desk.data) : null,
                  { lines: group.lines, heldUp: map.heldUp },
                ),
              taskOfNumber: (number) => map.byNumber.get(number),
              openedTaskId,
              onOpenTask,
              phone: narrow,
            }
            const label = `Group ${i + 1} of ${shown.length}`
            const key = keys.get(group)
            return narrow ? (
              <PhoneGroup key={key} group={group} label={label} context={context} />
            ) : (
              <WideGroup key={key} group={group} label={label} context={context} />
            )
          })}
        </>
      )}
    </section>
  )
}

/**
 * A key for each of the groups or layers, which it keeps while it loses and gains Tasks. So what is
 * left of it after a live update stays in place, scrolled as it was and with the focus in it.
 */
function useCarriedKeys<S>(sets: readonly S[], tasksOf: (set: S) => number[]): Map<S, number> {
  const [kept, setKept] = useState<ReadonlyMap<number, readonly number[]>>(new Map())
  const now = carryKeys(kept, sets.map(tasksOf))
  // By what is in them, as the sets are made anew by a refresh that changes nothing.
  if (JSON.stringify([...now]) !== JSON.stringify([...kept])) setKept(now)
  const keys = [...now.keys()]
  return new Map(sets.map((set, i) => [set, keys[i]]))
}

/**
 * Gives the focus back to the button that had it, where a live update has put its Task in another
 * layer or group and so drawn its item anew. React tells of no blur then, as it does of any other.
 */
function useKeptFocus(section: RefObject<HTMLElement | null>) {
  const focused = useRef<{ taskId: string; text: string | null } | null>(null)
  useLayoutEffect(() => {
    const was = focused.current
    if (!was || document.activeElement !== document.body) return
    const buttons = [
      ...(section.current?.querySelectorAll<HTMLElement>(
        `[data-task-id="${was.taskId}"] button`,
      ) ?? []),
    ]
    const same = buttons.find((button) => button.textContent === was.text)
    const title = buttons.find((button) => button.matches('.blocked-title'))
    ;(same ?? title)?.focus({ preventScroll: true })
  })
  return {
    onFocus: ({ target }: FocusEvent<HTMLElement>) => {
      const taskId = target.closest<HTMLElement>('[data-task-id]')?.dataset.taskId
      focused.current = taskId ? { taskId, text: target.textContent } : null
    },
    onBlur: () => {
      focused.current = null
    },
  }
}

/** One column, each Task under the one it waits for, joined by lines down the left side. */
function PhoneGroup({
  group,
  label,
  context,
}: {
  group: MapGroup<CardTask>
  label: string
  context: ItemContext
}) {
  return (
    <ul className="blocked-rows" aria-label={label}>
      {group.rows.map(({ task, indent }) => (
        <li key={task.id} style={{ '--indent': indent } as CSSProperties}>
          <Item task={task} context={context} />
        </li>
      ))}
    </ul>
  )
}

type Drawn = { line: MapLine; d: string }

/**
 * A column to a layer, the Tasks to begin with on the left, with lines drawn behind them. Hovering
 * or focusing an item brings out its own lines, which its words say as well.
 */
function WideGroup({
  group,
  label,
  context,
}: {
  group: MapGroup<CardTask>
  label: string
  context: ItemContext
}) {
  const grid = useRef<HTMLDivElement>(null)
  const [drawn, setDrawn] = useState<Drawn[]>([])
  const [active, setActive] = useState<number | null>(null)
  const layerKeys = useCarriedKeys(group.layers, layerTasks)

  useLayoutEffect(() => {
    const element = grid.current
    if (!element) return
    const cells = new Map(
      [...element.querySelectorAll<HTMLElement>('[data-cell]')].map((cell) => [
        cell.dataset.cell,
        cell,
      ]),
    )
    const layers = groupLayers(group)
    const measure = () => {
      const origin = element.getBoundingClientRect()
      if (origin.width === 0) return // out of sight, where nothing has a place
      const next = group.lines.map((line) => {
        const places = linePath(line, layers).map((key) => {
          const { left, right, top, height } = cells.get(key)!.getBoundingClientRect()
          return { left: left - origin.left, right: right - origin.left, y: top - origin.top + height / 2 }
        })
        return { line, d: curve(places) }
      })
      setDrawn((now) =>
        now.length === next.length && now.every((one, i) => one.d === next[i].d && one.line === next[i].line)
          ? now
          : next,
      )
    }
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    for (const cell of cells.values()) observer.observe(cell)
    measure()
    return () => observer.disconnect()
  }, [group])

  const own = drawn.filter(({ line }) => line.from === active || line.to === active)
  return (
    <div className="blocked-scroll">
      <div
        ref={grid}
        className="blocked-grid"
        role="list"
        aria-label={label}
        style={{ '--layers': group.layers.length } as CSSProperties}
      >
        <svg className="blocked-lines" aria-hidden="true">
          {drawn.map(({ line, d }) => (
            <path key={`${line.from}-${line.to}`} d={d} data-kind={line.kind} />
          ))}
          {own.map(({ line, d }) => (
            <path key={`own-${line.from}-${line.to}`} d={d} data-kind={line.kind} data-own />
          ))}
        </svg>
        {group.layers.map((cells) => (
          <div key={layerKeys.get(cells)} role="presentation" className="blocked-layer">
            {cells.map(({ key, task }) =>
              task ? (
                <div
                  key={key}
                  role="listitem"
                  data-cell={key}
                  onPointerEnter={(e) => e.pointerType === 'mouse' && setActive(task.id)}
                  onPointerLeave={() => setActive(null)}
                  onFocus={() => setActive(task.id)}
                  onBlur={() => setActive(null)}
                >
                  <Item task={task} context={context} />
                </div>
              ) : (
                <div key={key} aria-hidden="true" className="blocked-lane" data-cell={key} />
              ),
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

/** A line through these cells: straight along each lane, and bending only between the layers. */
function curve(places: { left: number; right: number; y: number }[]): string {
  const round = (n: number) => Math.round(n * 10) / 10
  return places
    .map(({ left, right, y }, i) => {
      if (i === 0) return `M${round(right)} ${round(y)}`
      const from = places[i - 1]
      const middle = round((from.right + left) / 2)
      const bend = `C${middle} ${round(from.y)} ${middle} ${round(y)} ${round(left)} ${round(y)}`
      return i < places.length - 1 ? `${bend}H${round(right)}` : bend
    })
    .join('')
}

function Item({ task, context }: { task: CardTask; context: ItemContext }) {
  const item = context.itemOf(task)
  const { step } = item
  return (
    <div
      className="blocked-item"
      data-task-id={task.id}
      data-tone={item.tone ?? undefined}
      data-open={context.openedTaskId === task.id || undefined}
    >
      {item.beginHere && <span className="blocked-begin">Begin here</span>}
      <button
        type="button"
        className="blocked-title"
        aria-current={context.openedTaskId === task.id || undefined}
        onClick={() => context.onOpenTask(task.id)}
      >
        <TaskNumber number={task.number} />
        {task.title}
      </button>
      <span className="desk-row-meta">
        <span className="desk-meta-parts">
          {item.state.map(({ text, tone }) =>
            tone ? (
              <span key={text}>
                <span className="desk-state" data-tone={tone}>
                  {text}
                </span>
              </span>
            ) : (
              <span key={text}>
                {/* Plain on a phone, where a number to press makes its line twice as tall. */}
                {context.phone ? text : <LinkedText text={text} context={context} />}
              </span>
            ),
          )}
        </span>
      </span>
      {item.blockedBy && (
        <span className="blocked-line" data-blocked>
          <Icon name="lock" />
          <LinkedText text={item.blockedBy} context={context} />
        </span>
      )}
      {item.lines.map((line) => (
        <span key={line} className="blocked-line">
          <LinkedText text={line} context={context} />
        </span>
      ))}
      {step?.form === 'button' ? (
        <button
          type="button"
          className="blocked-act"
          onClick={() =>
            step.opens.to === 'run' ? openRun(step.opens.runId) : openTerminal(step.opens.taskId)
          }
        >
          {step.text}
        </button>
      ) : (
        step && (
          <span className="blocked-line" data-form={step.form}>
            <LinkedText text={step.text} context={context} />
          </span>
        )
      )}
    </div>
  )
}

/** cdeck's own words about a Task, in which each Task number opens that Task. */
function LinkedText({ text, context }: { text: string; context: ItemContext }) {
  // A comma or full stop stays by its number, which is wider to press than it looks on a phone.
  return text.split(/(T-\d+[,.]?)/).map((part, i) => {
    const [, number, mark] = /^(T-\d+)([,.]?)$/.exec(part) ?? []
    if (!number) return part && <span key={i}>{part}</span>
    const task = context.taskOfNumber(Number(number.slice(2)))
    if (!task) return <span key={i}>{part}</span>
    return (
      <span key={i} className="blocked-ref">
        <button
          type="button"
          title={task.title}
          onClick={() => context.onOpenTask(task.id)}
        >
          {number}
        </button>
        {mark}
      </span>
    )
  })
}
