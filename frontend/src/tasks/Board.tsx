import { CardLabels } from './LabelsSection'
import { FilterNotice } from './LabelFilter'
import { filterBoard, filteredCount, hasCard, staysPut } from './labelFilter'
import { emptiedIntake, filterIntake, intakeCards } from './intake'
import { focusInIntake } from './intakeFocus'
import { IntakeList, IntakeSection } from './IntakeCards'
import { useIntakeOpen } from './useIntakeOpen'
import { useReadAhead } from './useReadAhead'
import {
  useEffect,
  useEffectEvent,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type Ref,
  type RefObject,
} from 'react'
import {
  DndContext,
  useDroppable,
  type CollisionDetection,
  type DragEndEvent,
} from '@dnd-kit/core'
import { SortableContext, useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  BOTTOM,
  COLUMNS,
  useBoard,
  useMoveTask,
  useTask,
  type BoardColumnName,
  type CardTask,
} from './api'
import { CardRunLine, CardRunLinks } from '../workflows/CardRunLine'
import { CardTriggerNotes } from '../workflows/CardTriggerNotes'
import { RunChildrenButton } from '../workflows/RunChildrenButton'
import { RunNextButton } from '../workflows/RunNextButton'
import { WorkflowMenu } from '../workflows/WorkflowMenu'
import { offersWorkflow, runLineTakesOffer } from '../workflows/workflowButton'
import { BlockedMap } from './BlockedMap'
import { blockedByNumbers } from './blockers'
import { doneRange } from './doneRange'
import type { BoardView } from './BoardViewSwitch'
import { cardSortingStrategy, dropUnderPointer, noDrag, useCardSensors } from './cardDrag'
import { ColumnTabs, type TabColumn } from './ColumnTabs'
import { useNarrowScreen, usePanelPlacement } from '../layout'
import { pointInRect } from '../panes'
import { setLeaveGuard } from '../leaveGuard'
import { STAY, afterClosing, openTerminal, useBackToClose } from '../navigation'
import { isBoardPath } from '../routes'
import { useEscape } from '../shortcuts'
import { useTouchInput } from '../touch'
import { useProjectColourStyle } from '../projects/api'
import { HandoffNotePreview } from './HandoffNote'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import type { ClosedTask, MapButton } from './mapFocus'
import { focusMapOnClose } from './mapFocusDom'
import { MoveButton, type Moving } from './MoveButton'
import { isDraftChanged, useNoteDrafts } from './noteDrafts'
import { NewSession } from './NewSession'
import { NewTask } from './NewTask'
import { pickOpenedTask } from './openedTask'
import { ParentCardPart } from './ParentCardPart'
import { SessionControls, SessionError, type Opening } from './SessionControls'
import { StopOnDoneDialog } from './StopOnDoneDialog'
import { TaskNumber } from './TaskNumber'
import { TaskPanel } from './TaskPanel'
import { TrackControl } from './TrackControl'
import { CardPriority } from './CardPriority'
import { useUnsavedText } from './unsavedText'
import { useSessionOpening, type Refusal } from './useSessionOpening'

const columnDropId = (column: BoardColumnName) => `column-${column}`

/** A move to Done of a Task with a live Session, waiting to hear whether to Stop it. */
type PendingDone = { title: string; agent: string; confirm: (stopSession: boolean) => void }

/** What the app's header and links ask of the Board on screen. */
export type BoardHandle = {
  /** Open a Task of its Project, unless you choose to stay in the one that is open. */
  openTask: (taskId: number) => void
  /** Go back to the Board from the Task that fills the page, if one does, unless you stay. */
  closePage: () => void
}

const CLOSE_QUESTION = 'Close this Task and lose your unsaved changes?'

export function Board(props: {
  ref?: Ref<BoardHandle>
  projectId: number
  initialOpenTaskId: number | null
  /** Called once that Task has been taken to open, so that it isn't opened again later. */
  onInitialOpened: () => void
  onOpenInProject: (projectId: number, taskId: number) => void
  /** Its Cards, or the map of the Blocked Tasks in their place. */
  view: BoardView
  /** The Labels chosen to narrow the board to; none shows it all. */
  labelFilter: string[]
  onClearLabelFilter: () => void
}) {
  const { projectId } = props
  const [allDone, setAllDone] = useState(false)
  const filtering = props.labelFilter.length > 0
  const showsMap = props.view === 'blocked'
  const asked = useBoard(projectId, allDone, filtering)
  // Kept up beside it, to go back to when the whole of Done can't be read.
  const limited = useBoard(projectId, false, filtering)
  const data = asked.data ?? limited.data
  const [allDoneFailed, setAllDoneFailed] = useState(false)
  if (allDone && asked.isError && !asked.data) {
    setAllDone(false)
    setAllDoneFailed(true)
  }
  // While all of Done is read, the view before it stands in: the limited one, or, when a Label has
  // just been chosen, one that has everything already.
  const showsAllDone =
    allDone &&
    data !== undefined &&
    (!asked.isPlaceholderData || data.done.filter(hasCard).length >= data.done_total)
  const [openTaskId, setOpenTaskId] = useState<number | null>(props.initialOpenTaskId)
  const noteDrafts = useNoteDrafts()
  const [pendingDone, setPendingDone] = useState<PendingDone | null>(null)
  const move = useMoveTask(projectId, showsAllDone, filtering)
  const { opening, handleRefusal, isAsked, dialogs, refusal } =
    useSessionOpening(openTerminal)
  const sensors = useCardSensors()
  // What the Card now being dragged, if any, was picked up with.
  const [draggedBy, setDraggedBy] = useState<'touch' | 'mouse' | null>(null)
  const narrow = useNarrowScreen()
  const placement = usePanelPlacement()
  // The Column the phone layout shows below Now.
  const [tab, setTab] = useState<TabColumn>('next')
  // Intake, unfolded in the wide layout. It starts folded (ADR-0082).
  const [intakeOpen, setIntakeOpen] = useIntakeOpen(projectId, () => setTab('intake'))
  // Whether the last move was asked for with the Task panel's **Move**.
  const [movedFromPanel, setMovedFromPanel] = useState(false)
  // What the board was read with, Child Tasks without a Card included while it is filtered.
  const listedTasks = data ? [...COLUMNS.flatMap((c) => data[c.name]), ...data.intake] : []
  // The Cards, which is all there is without a filter: positions are those among them.
  const cards = Object.fromEntries(
    COLUMNS.map((c) => [c.name, data ? data[c.name].filter(hasCard) : []]),
  ) as Record<BoardColumnName, CardTask[]>
  const filtered = data && filtering ? filterBoard(data, props.labelFilter) : null
  // What is shown, in each Column.
  const shown = filtered?.columns ?? cards
  // Intake is none of the Columns: it has a button or a tab of its own while it holds a Task.
  const inIntake = data ? intakeCards(data.intake) : []
  const intake = data && filtering ? filterIntake(data.intake, props.labelFilter) : null
  const intakeShown = intake?.cards ?? inIntake
  const intakeCount = intake ? filteredCount(intake.cards.length, intake.total) : inIntake.length
  const hasIntake = inIntake.length > 0
  useReadAhead(projectId, { hasIntake, narrow, tab, unfolded: intakeOpen })
  // Emptied, it folds, and the phone's tab goes over to Next.
  const emptied = emptiedIntake({
    loaded: data !== undefined,
    hasIntake,
    isPlaceholderData: asked.isPlaceholderData,
    isFetching: asked.isFetching,
  })
  if (emptied && (tab === 'intake' || intakeOpen)) {
    if (tab === 'intake') setTab('next')
    setIntakeOpen(false)
  }
  // A Column's count, out of all the Tasks looked in while filtered. Done's is of all its Cards,
  // whether or not they are shown.
  const countOf = (column: Exclude<TabColumn, 'intake'>) =>
    filtered
      ? filteredCount(shown[column].length, filtered.totals[column])
      : column === 'done' && data
        ? data.done_total
        : shown[column].length
  // The Cards that stay where they are: a Child Task shown without a Card of its own, or with one
  // because its Parent Task is in Done. Neither is dragged or moved.
  const fixedIds = new Set([
    ...(filtered?.cardless ?? []),
    ...listedTasks.filter((t) => hasCard(t) && staysPut(t)).map((t) => t.id),
  ])
  const listedTask = listedTasks.find((t) => t.id === openTaskId)
  // A Task the board does not list, such as an old one in Done, opened from the tree.
  // The Task last listed stands in while it is read, so that moving it off the board from its own
  // panel (a Child Task out of Now) does not close the panel and lose what is typed in it.
  const [lastListed, setLastListed] = useState<CardTask>()
  if (listedTask && listedTask !== lastListed) setLastListed(listedTask)
  const unlisted = useTask(data && !listedTask ? openTaskId : null, lastListed)
  // While another Task is read, the one it was opened from stays, so that the Board doesn't show
  // for a moment between the two. It can't be used meanwhile.
  const [lastRead, setLastRead] = useState<CardTask>()
  const {
    openedFrom,
    shown: openedTask,
    loadingAnother,
    failed,
  } = pickOpenedTask<CardTask>({
    openId: openTaskId,
    projectId,
    boardRead: data !== undefined,
    listed: listedTask,
    reading: unlisted,
    lastRead,
  })
  if (openedFrom !== lastRead) setLastRead(openedFrom)
  // Why the Task last asked for could not be opened, shown with the one gone back to.
  const [openFailure, setOpenFailure] = useState<{ taskId: number; reason: string } | null>(null)
  if (failed) {
    setOpenTaskId(failed.backTo)
    setOpenFailure({ taskId: failed.backTo, reason: failed.reason })
  }
  // The draft of a Handoff note is given up only once another Task has been read in its place.
  const readId = openedTask && !loadingAnother ? openedTask.id : null
  const lastReadId = useRef<number | null>(null)
  useEffect(() => {
    if (readId === null) return
    if (lastReadId.current !== null && lastReadId.current !== readId) {
      noteDrafts.set(lastReadId.current, undefined)
    }
    lastReadId.current = readId
  }, [readId, noteDrafts])
  // Above 900 px the Task takes the Board's place, which stays mounted out of sight.
  const fillsPage = placement === 'page' && openedTask !== undefined
  const unsavedText = useUnsavedText()
  // Here, not in the panel, which is remounted when its Task is linked.
  useBackToClose(
    () => {
      // Gone back further, to another page: that was asked about already, by the leave guard.
      if (!isBoardPath(window.location.pathname)) showPanel(null)
      else if (!goToTask(null)) return STAY
    },
    openedTask !== undefined,
    { fillsPage: true },
  )
  useEscape(() => goToTask(null), fillsPage)
  const mayLoseText = useEffectEvent(askToLoseText)
  useEffect(() => {
    if (fillsPage) return setLeaveGuard(() => mayLoseText())
  }, [fillsPage])
  // The number last pressed in the Blocked view to open a Task, until one is opened another way.
  const pressedInMap = useRef<MapButton | null>(null)
  useFillingPage(openedTask?.id ?? null, fillsPage, pressedInMap)
  // The Task just taken on, whose Card gets the focus once its panel has closed.
  const [takenOn, setTakenOn] = useState<{ taskId: number } | null>(null)
  useLayoutEffect(() => {
    if (!takenOn) return
    const focused = focusInIntake(takenOn.taskId)
    // Once the panel's history entry is left, which puts the scroll position back.
    // The whole Card, for the line that says where its Take on stands.
    afterClosing(() => (focused?.closest('.card') ?? focused)?.scrollIntoView({ block: 'nearest' }))
  }, [takenOn])

  useImperativeHandle(props.ref, () => ({
    openTask: goToTask,
    closePage: () => {
      if (fillsPage) goToTask(null)
    },
  }))
  const initialOpened = useEffectEvent(props.onInitialOpened)
  useEffect(() => initialOpened(), [])

  // In the phone layout a Card held by a finger is only reordered, as Move changes its Column: its
  // own Column is all that it can be dropped on.
  const collisionDetection: CollisionDetection = (args) => {
    if (!data) return []
    // Over the board, the panel hides Columns that a drop is still found in by position.
    const panel = placement === 'over' ? document.querySelector('.task-panel') : null
    if (
      panel &&
      args.pointerCoordinates &&
      pointInRect(args.pointerCoordinates, panel.getBoundingClientRect())
    ) {
      return []
    }
    const columns = COLUMNS.map((c) => ({
      id: columnDropId(c.name),
      cardIds: shown[c.name].map((t) => t.id),
      previewsEnd: c.name === 'now' && !narrow,
    }))
    const reorderOnly = narrow && draggedBy === 'touch'
    return dropUnderPointer(
      reorderOnly ? columns.filter((c) => c.cardIds.includes(Number(args.active.id))) : columns,
    )(args)
  }

  function onDragEnd({ active, over, collisions }: DragEndEvent) {
    setDraggedBy(null)
    if (!over || !data) return
    const taskId = Number(active.id)
    const overId = String(over.id)
    let column: BoardColumnName
    let position: number
    const overColumn = COLUMNS.find((c) => columnDropId(c.name) === overId)
    if (overColumn) {
      column = overColumn.name
      position = cards[column].length
    } else {
      const overTask = COLUMNS.flatMap((c) => cards[c.name]).find((t) => t.id === Number(overId))
      if (!overTask) return
      column = overTask.column as BoardColumnName // a Card of one of the Columns
      // Past the Cards, where the last of them stands in for the end of its Column.
      position = collisions?.[0]?.data?.atEnd
        ? cards[column].length
        : cards[column].findIndex((t) => t.id === overTask.id)
    }
    const current = cards[column].findIndex((t) => t.id === taskId)
    if (current === position) return
    // A Child Task without a Card is no Card to move: it is not dragged to Next or Later.
    const task = COLUMNS.flatMap((c) => cards[c.name]).find((t) => t.id === taskId)
    if (task) moveTask(task, column, position)
  }

  /** A move asked for here, by a drag or by the panel's **Move** (`fromPanel`). */
  function moveTask(task: CardTask, column: BoardColumnName, position: number, fromPanel = false) {
    setMovedFromPanel(fromPanel)
    const vars = { taskId: task.id, column, position, stop_session: false }
    if (column === 'done' && task.column !== 'done' && task.has_session) {
      // Asked before the move is made, so that cancelling leaves the board alone.
      setPendingDone({
        title: task.title,
        agent: task.agent,
        confirm: (stopSession) => requestMove({ ...vars, stop_session: stopSession }),
      })
      return
    }
    requestMove(vars)
  }

  function requestMove(vars: Parameters<typeof move.mutate>[0]) {
    move.mutate(vars, {
      onError: (error) => handleRefusal(error, (more) => requestMove({ ...vars, ...more })),
    })
  }

  /**
   * Closing the panel gives up the draft of the Handoff note, of the Task on screen and of the one
   * asked for. Opening another Task's does so once that one has been read.
   */
  function showPanel(taskId: number | null) {
    if (taskId === null) {
      for (const id of [openTaskId, openedFrom?.id]) {
        if (id != null) noteDrafts.set(id, undefined)
      }
    }
    setOpenFailure(null)
    setOpenTaskId(taskId)
  }

  /**
   * Whether to give up what is typed in the open Task, asking if there is any. While another Task
   * is read nothing more can be typed, and what was has been asked about.
   */
  function askToLoseText(): boolean {
    if (!openedTask || loadingAnother) return true
    const draft = noteDrafts.get(openedTask.id)
    const unsaved = unsavedText.any() || (draft !== undefined && isDraftChanged(draft))
    return !unsaved || window.confirm(CLOSE_QUESTION)
  }

  /**
   * Open another Task, or with null none, unless you choose to stay. Returns whether it did. Where
   * the Task doesn't fill the page you don't close it by accident, so that asks nothing.
   */
  function goToTask(taskId: number | null): boolean {
    if (taskId === openTaskId) return true
    if ((taskId !== null || fillsPage) && !askToLoseText()) return false
    // From one Task to another, closing still goes back to where the first was opened from.
    if (!openedTask) pressedInMap.current = null
    showPanel(taskId)
    return true
  }

  /**
   * A press of Take on was accepted: close the Task, back at Intake, unfolded or its tab chosen.
   * Opened from the Blocked view, it closes back to that.
   */
  function backToIntake(taskId: number) {
    if (!goToTask(null) || showsMap) return
    setIntakeOpen(true)
    setTab('intake')
    setTakenOn({ taskId })
  }

  function openFromMap(taskId: number, pressed: MapButton | null) {
    if (goToTask(taskId)) pressedInMap.current = pressed
  }

  const panelMoving: Moving = {
    pending: move.isPending,
    onMove: (task, column) => moveTask(task, column, BOTTOM, true),
  }

  const moving: Moving = {
    pending: move.isPending,
    // Done keeps its own order, newest finished first, wherever a Task is put in it.
    onMove: (task, column) => moveTask(task, column, BOTTOM),
  }

  function openTask(task: CardTask) {
    if (task.project_id === projectId) goToTask(task.id)
    else props.onOpenInProject(task.project_id, task.id)
  }

  function openParent(task: CardTask) {
    if (task.parent_id == null) return
    if (task.project_id === projectId) goToTask(task.parent_id)
    else props.onOpenInProject(task.project_id, task.parent_id)
  }

  if (!data && asked.isPending) return <p className="board-status">Loading…</p>
  // A failed refetch keeps the board last loaded, so an open panel and its drafts survive.
  if (!data) {
    return (
      <p className="board-status" role="alert">
        {showsMap ? 'Could not load the Blocked Tasks.' : 'Could not load the board.'}
      </p>
    )
  }

  const belowNow = COLUMNS.filter(
    (c): c is { name: Exclude<TabColumn, 'intake'>; label: string } => c.name !== 'now',
  )
  const tabs: { name: TabColumn; label: string; count: number | string }[] = belowNow.map((c) => ({
    ...c,
    count: countOf(c.name),
  }))
  if (hasIntake) tabs.push({ name: 'intake', label: 'Intake', count: intakeCount })
  const moveFailed = move.isError && !isAsked(move.error)
  // A refused **Move** of the panel shows in the panel, right under it, at every width, and only in
  // the panel of the Task it was for. Where no panel is open it shows at the top. A refused drag
  // shows in a panel that hides the top, but stays with the Board when a Task takes its place.
  const moveErrorInPanel =
    moveFailed &&
    openedTask !== undefined &&
    (movedFromPanel ? move.variables?.taskId === openedTask.id : placement !== 'page')
  const moveErrorAtTop =
    moveFailed && !moveErrorInPanel && !(movedFromPanel && openedTask !== undefined)
  const moveError = moveFailed && (
    <MoveError
      message={move.error.message}
      scrollTo={narrow || (moveErrorInPanel && movedFromPanel)}
    />
  )
  // A refused Start or Resume shows in the panel of the Task it was for, and with the Board while
  // another's hides that. A panel over the Board leaves Cards to press Start on, and hides the top,
  // so it shows theirs too, but never with their Start fresh, which would read as its own Task's.
  const refusalIsOpened = openedTask !== undefined && refusal?.taskId === openedTask.id
  const refusalInPanel = refusalIsOpened || (openedTask !== undefined && placement === 'over')
  const sessionError = refusal && (
    <SessionError
      error={refusal.error}
      onStartFresh={refusalInPanel && !refusalIsOpened ? undefined : refusal.onStartFresh}
    />
  )
  // An open panel hides the top of the board, or all of it, so it shows this itself.
  const sessionsUnavailable = data.sessions_error && (
    <p role="alert" className="board-alert">
      Sessions are unavailable: {data.sessions_error}
    </p>
  )

  return (
    <>
    <div hidden={fillsPage}>
      {moveErrorAtTop && moveError}
      {!refusalInPanel && sessionError}
      {!openedTask && sessionsUnavailable}
    </div>
    <DndContext
      sensors={sensors}
      collisionDetection={collisionDetection}
      onDragStart={({ activatorEvent }) =>
        setDraggedBy(activatorEvent.type === 'touchstart' ? 'touch' : 'mouse')
      }
      onDragEnd={onDragEnd}
      onDragCancel={() => setDraggedBy(null)}
    >
    {dialogs}
    {pendingDone && (
      <StopOnDoneDialog
        title={pendingDone.title}
        agent={pendingDone.agent}
        onCancel={() => setPendingDone(null)}
        onConfirm={(stopSession) => {
          pendingDone.confirm(stopSession)
          setPendingDone(null)
        }}
      />
    )}
    {filtering && !fillsPage && (
      <FilterNotice
        chosen={props.labelFilter}
        groups={showsMap}
        onClear={props.onClearLabelFilter}
      />
    )}
    {showsMap && (
      <BlockedMap
        projectId={projectId}
        labelFilter={props.labelFilter}
        openedTaskId={openedTask?.id}
        onOpenTask={openFromMap}
        hidden={fillsPage}
      />
    )}
    {/* In the phone layout nothing may widen the page, a Card dragged sideways included. While a
        Task fills the page, or the map is shown, it is out of sight but mounted, with what is typed
        and chosen in it. */}
    <div className="board" data-phone={narrow || undefined} hidden={fillsPage || showsMap}>
      {!narrow && hasIntake && (
        <IntakeSection
          count={intakeCount}
          open={intakeOpen}
          onToggle={() => setIntakeOpen(!intakeOpen)}
          cards={intakeShown}
          openedTaskId={openedTask?.id}
          onOpen={openTask}
          onOpenParent={openParent}
        />
      )}
      <Column
        projectId={projectId}
        name="now"
        label="Now"
        tasks={shown.now}
        fixedIds={fixedIds}
        onOpen={openTask}
        onOpenParent={openParent}
        onRefusal={handleRefusal}
        isAsked={isAsked}
        opening={opening}
        moving={moving}
        openedTaskId={openedTask?.id}
        wip={data.wip}
        phone={narrow}
      />
      <div className="board-below">
        <ColumnTabs
          tabbed={narrow}
          tabs={tabs}
          selected={tab}
          onSelect={setTab}
          cardDragged={draggedBy !== null}
        >
          {belowNow.map((column) => (
            <Column
              key={column.name}
              projectId={projectId}
              name={column.name}
              label={column.label}
              tasks={shown[column.name]}
              fixedIds={fixedIds}
              count={countOf(column.name)}
              runNextCards={column.name === 'next' ? cards.next : undefined}
              onOpen={openTask}
              onOpenParent={openParent}
              onRefusal={handleRefusal}
              isAsked={isAsked}
              opening={opening}
              moving={moving}
              openedTaskId={openedTask?.id}
              doneRange={
                column.name === 'done' ? (
                  <DoneRange
                    limit={data.done_limit}
                    total={data.done_total}
                    showsAll={showsAllDone}
                    loading={allDone && !showsAllDone}
                    failed={allDoneFailed}
                    onToggle={() => {
                      setAllDoneFailed(false)
                      setAllDone(!allDone)
                    }}
                  />
                ) : undefined
              }
              phone={narrow}
              hidden={narrow && column.name !== tab}
            />
          ))}
          {narrow && hasIntake && tab === 'intake' && (
            <section aria-label="Intake" className="column phone-column">
              <IntakeList
                cards={intakeShown}
                openedTaskId={openedTask?.id}
                onOpen={openTask}
                onOpenParent={openParent}
              />
            </section>
          )}
        </ColumnTabs>
      </div>
    </div>
    {/* In this one place at every width, so that resizing keeps all that is typed in it. */}
    {openedTask && (
      <TaskPanel
        // Remounts if the Task gains or loses its Issue, so the fields start from its text.
        key={`${openedTask.id}:${openedTask.issue_number}`}
        task={openedTask}
        loadingAnother={loadingAnother}
        openFailure={openFailure?.taskId === openedTask.id ? openFailure.reason : null}
        onClose={() => goToTask(null)}
        onTakenOn={() => backToIntake(openedTask.id)}
        onDeleted={() => showPanel(null)}
        opening={opening}
        moving={panelMoving}
        noteDrafts={noteDrafts}
        reportUnsaved={unsavedText.report}
        onOpenTask={goToTask}
        alerts={
          <>
            {moveErrorInPanel && moveError}
            {refusalInPanel && sessionError}
            {sessionsUnavailable}
          </>
        }
      />
    )}
    </DndContext>
    </>
  )
}

/** Puts the focus on the Task's Card, if it has one on the Board. Returns whether it did. */
function focusCard(taskId: number | null): boolean {
  const title = document.querySelector<HTMLElement>(`.card[data-task-id="${taskId}"] .card-title`)
  title?.focus({ preventScroll: true })
  return title !== null
}

/**
 * Has the Task that `fills` the page start at its top, with the focus on its title, and the Board
 * come back scrolled as it was, with the focus on the Task's Card, or on that of the Task first
 * opened. In the Blocked view it goes to the number `pressed` there, if any, or to an item. Where
 * only the window's width has changed, the focus stays where it is, in view. At the other widths,
 * where the Board stays as it is under the panel, the Blocked view gets the focus back from a panel
 * that closes with it.
 */
function useFillingPage(
  openedId: number | null,
  fills: boolean,
  pressed: RefObject<MapButton | null>,
) {
  const scrolledTo = useRef(0)
  const last = useRef<{ openedId: number | null; fills: boolean }>({ openedId: null, fills: false })
  const firstOpened = useRef<number | null>(null)

  useLayoutEffect(() => {
    if (fills) return
    // Kept as it goes: once the Task has taken the Board's place, the page is no longer as long.
    const keep = () => {
      scrolledTo.current = window.scrollY
    }
    window.addEventListener('scroll', keep, { passive: true })
    return () => window.removeEventListener('scroll', keep)
  }, [fills])

  useLayoutEffect(() => {
    const was = last.current
    last.current = { openedId, fills }
    if (was.openedId === null) firstOpened.current = openedId
    const map = document.querySelector<HTMLElement>('.blocked-map')
    const task: ClosedTask = {
      pressed: pressed.current,
      closed: was.openedId,
      firstOpened: firstOpened.current,
    }
    if (!fills && !was.fills) {
      const closed = openedId === null && was.openedId !== null
      const lost = document.activeElement === document.body
      if (closed && lost && map) focusMapOnClose(map, task)
      return
    }
    window.scrollTo(0, fills ? 0 : scrolledTo.current)
    const panel = document.querySelector('.task-panel')
    if (openedId !== null && openedId === was.openedId) {
      const focused = document.activeElement
      if (panel?.contains(focused)) focused?.scrollIntoView({ block: 'nearest' })
    } else if (openedId !== null) {
      panel?.querySelector<HTMLElement>('.panel-title-row h2')?.focus({ preventScroll: true })
    } else if (map) {
      focusMapOnClose(map, task)
    } else if (!focusCard(was.openedId)) {
      focusCard(firstOpened.current)
    }
  }, [openedId, fills, pressed])
}

/**
 * Why a move failed. With `scrollTo`, as in the phone layout, where the **Move** used may be far
 * down the page or the panel, it scrolls into view.
 */
function MoveError({ message, scrollTo }: { message: string; scrollTo: boolean }) {
  const alert = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (scrollTo) alert.current?.scrollIntoView({ block: 'nearest' })
  }, [scrollTo])
  return (
    <p ref={alert} role="alert" className="board-alert">
      Could not move the Task: {message}
    </p>
  )
}

function Column(props: {
  projectId: number
  name: BoardColumnName
  label: string
  tasks: CardTask[]
  /** The Tasks that stay where they are, and can't be dragged or moved. */
  fixedIds: Set<number>
  /** The count beside its name, not shown at 0. Now has its WIP status instead. */
  count?: number | string
  onOpen: (task: CardTask) => void
  /** Open the Parent Task a Card in Now is under. */
  onOpenParent: (task: CardTask) => void
  onRefusal: Refusal
  isAsked: (error: unknown) => boolean
  opening: Opening
  moving: Moving
  /** The Task whose panel is open, if any. */
  openedTaskId: number | undefined
  /** In Done: how many of its Cards show, said when it holds more than the last ones. */
  doneRange?: ReactNode
  /** In Next in the wide layout: all its Cards, which **▷ Run Next** runs whatever is filtered. */
  runNextCards?: CardTask[]
  /** Only the Now strip carries the WIP status. */
  wip?: { count: number; target: number; cap: number; over_target: boolean }
  /** In the phone layout, where its controls are big enough to tap and its Cards have **Move**. */
  phone: boolean
  /** Kept mounted out of sight, so that a Task half written here stays. Nothing drops on it. */
  hidden?: boolean
}) {
  const [adding, setAdding] = useState(false)
  const { setNodeRef } = useDroppable({ id: columnDropId(props.name), disabled: props.hidden })
  // In the wide layout Now's Cards sit in equal columns, in Column order, a lone one at full width.
  const nowGrid = props.name === 'now' && !props.phone
  return (
    <section
      ref={setNodeRef}
      aria-label={props.label}
      className={props.phone ? 'column phone-column' : 'column'}
      data-column={props.name}
      data-over-target={props.wip?.over_target || undefined}
      hidden={props.hidden}
      style={{
        flex: 1,
        minWidth: 0,
        // A Card dragged sideways must not widen the page, which would then scroll under the drag.
        ...(nowGrid && { overflowX: 'clip' }),
      }}
    >
      <header className="column-head">
        <h2>
          {props.label}
          {props.wip ? (
            <span className="column-count" data-over-target={props.wip.over_target || undefined}>
              {props.wip.count} of {props.wip.target}
              {props.wip.over_target && ' (over target)'}
            </span>
          ) : (
            // The phone layout's tabs carry the count already.
            !props.phone && !!props.count && <span className="column-count">{props.count}</span>
          )}
        </h2>
        {props.name === 'now' && <NewSession projectId={props.projectId} opening={props.opening} />}
        {props.runNextCards && (
          <RunNextButton projectId={props.projectId} cards={props.runNextCards} />
        )}
        <button
          className="column-add"
          aria-label={`Add task to ${props.label}`}
          onClick={() => setAdding(true)}
        >
          <Icon name="plus" />
        </button>
      </header>
      {adding && (
        <NewTask
          projectId={props.projectId}
          column={props.name}
          onDone={() => setAdding(false)}
          onRefusal={props.onRefusal}
          isAsked={props.isAsked}
        />
      )}
      {props.doneRange}
      <SortableContext items={props.tasks.map((t) => t.id)} strategy={cardSortingStrategy}>
        <ul className="card-list" data-grid={nowGrid || undefined}>
          {props.tasks.map((task) => (
            <SortableCard
              key={task.id}
              task={task}
              open={task.id === props.openedTaskId}
              onOpen={props.onOpen}
              onOpenParent={props.onOpenParent}
              opening={props.opening}
              moving={props.phone && !props.fixedIds.has(task.id) ? props.moving : undefined}
              hidden={props.hidden}
              fixed={props.fixedIds.has(task.id)}
              unscaled={nowGrid}
            />
          ))}
        </ul>
      </SortableContext>
    </section>
  )
}

/** Which of Done's Cards show, the last ones or all, with the button that changes it. */
function DoneRange(props: {
  limit: number
  total: number
  showsAll: boolean
  /** All were asked for, and the last ones show until they are read. */
  loading: boolean
  failed: boolean
  onToggle: () => void
}) {
  const range = doneRange(props.limit, props.total, props)
  if (!range) return null
  return (
    <>
      <div className="show-all" data-all={props.showsAll || undefined}>
        <span>{range.words}</span>
        {/* Not `disabled` while it loads, which would take the focus off it. */}
        <button
          type="button"
          className="quiet-button"
          aria-disabled={props.loading || undefined}
          onClick={props.loading ? undefined : props.onToggle}
        >
          <Icon name="chevronDown" className="fold-chevron" />
          {range.button}
        </button>
      </div>
      {props.failed && (
        <p role="alert" className="board-alert show-all-failed">
          Could not load all of Done. Try again.
        </p>
      )}
    </>
  )
}

function SortableCard({
  task,
  open,
  onOpen,
  onOpenParent,
  opening,
  moving,
  hidden,
  fixed,
  unscaled,
}: {
  task: CardTask
  /** Its panel is open. */
  open: boolean
  onOpen: (task: CardTask) => void
  onOpenParent: (task: CardTask) => void
  opening: Opening
  /** Given in the phone layout, for the Card's **Move**. */
  moving?: Moving
  /** Its Column is out of sight, so nothing is dragged to or from it. */
  hidden?: boolean
  /** It has no Card of its own, so it is not dragged. */
  fixed?: boolean
  /** Dragged, it keeps its own size rather than take that of what it is over. */
  unscaled: boolean
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: task.id,
    disabled: hidden || fixed,
  })
  const touch = useTouchInput()
  const projectStyle = useProjectColourStyle(task.project_id)
  const runInRow = runLineTakesOffer(task)
  const runLine = (
    <CardRunLine taskId={task.id} projectId={task.project_id} suggestion={task.suggestion} />
  )
  return (
    <li
      ref={setNodeRef}
      className="card"
      data-task-id={task.id}
      data-dragging={isDragging || undefined}
      style={{
        ...projectStyle,
        transform: (unscaled ? CSS.Translate : CSS.Transform).toString(transform),
        transition,
        // Long unbroken titles and label names wrap rather than widen the column's Cards.
        minWidth: 0,
        overflowWrap: 'anywhere',
        // Holding a Card picks it up, so it must not select text or open the browser's menu.
        ...(touch && {
          userSelect: 'none',
          WebkitUserSelect: 'none',
          WebkitTouchCallout: 'none',
        }),
      }}
      {...attributes}
      {...listeners}
    >
      <button
        className="card-title"
        aria-current={open || undefined}
        onClick={() => onOpen(task)}
      >
        {task.project_name && <small className="card-project">{task.project_name}</small>}
        <TaskNumber number={task.number} />
        {task.title}
        {/* Only in Now and Next, and only while no Session is known to be live: a live one's
            state shows instead, and an older note must never stand in for it. */}
        {(task.column === 'now' || task.column === 'next') &&
          task.has_session === false &&
          task.handoff_note && <HandoffNotePreview note={task.handoff_note} agent={task.agent} />}
      </button>
      {/* In the Card's top right corner. Pressing it only names the blockers, and drags nothing. */}
      {task.blocked && (
        <span {...noDrag} className="card-blocked">
          <IconButton icon="lock" label={blockedByNumbers(task)} pressShowsTip />
        </span>
      )}
      {/* Outside the button, as its own buttons can't nest in it. No drag starts from here. */}
      <ParentCardPart task={task} onOpenParent={() => onOpenParent(task)} />
      <CardPriority task={task} />
      <div {...noDrag} className="card-part card-runs">
        {!runInRow && runLine}
        <CardRunLinks taskId={task.id} projectId={task.project_id} />
        <CardTriggerNotes taskId={task.id} projectId={task.project_id} />
      </div>
      {/* One row of icons, each naming itself in a tooltip; what one opens goes under the row. */}
      <div {...noDrag} className="card-part card-actions">
        {runInRow ? runLine : <SessionControls task={task} opening={opening} onCard />}
        {offersWorkflow(task) && <WorkflowMenu task={task} />}
        <RunChildrenButton task={task} icon />
        <TrackControl task={task} />
        {task.pull_request_url && (
          <IconButton
            icon="pullRequest"
            label="Pull request"
            href={task.pull_request_url}
            target="_blank"
          />
        )}
        {moving && <MoveButton task={task} moving={moving} icon />}
      </div>
      <CardLabels task={task} />
      {task.issue_url && (
        <div className="card-part card-issue">
          {/* Outside the button: a link can't nest in it. Pressing it must not start a drag. */}
          <a
            href={task.issue_url}
            target="_blank"
            rel="noreferrer"
            aria-label={`Open issue #${task.issue_number} on GitHub`}
            {...noDrag}
          >
            #{task.issue_number}
          </a>
        </div>
      )}
    </li>
  )
}
