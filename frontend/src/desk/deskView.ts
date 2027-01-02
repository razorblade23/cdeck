import type { components } from '../api/schema'
import { activityLine, type ActivityLine } from '../workflows/attemptLines.ts'
import { queuedShort, runningTime } from '../workflows/runSummary.ts'
import { runListLabel, type RunState } from '../workflows/runStates.ts'
import { duration } from '../duration.ts'
import { namedTask } from '../tasks/taskNumber.ts'
import { plainReason } from '../workflows/readiness.ts'

/** An item of Needs you as the server lists it: it alone decides what needs you. */
export type NeedsYouRun = components['schemas']['NeedsYouRun']
export type NeedsYouSession = components['schemas']['NeedsYouSession']
export type NeedsYouItem = NeedsYouRun | NeedsYouSession
export type InProgressRun = components['schemas']['InProgressRun']
export type ToReviewRun = components['schemas']['ToReviewRun']
export type ChildRunItem = components['schemas']['ChildRunItem']
export type DeskData = components['schemas']['DeskRead']

type IntakeLine = DeskData['intake'][number]

/** A Project's line in the Intake section, which opens its Board with Intake open. */
export type IntakeRow = {
  key: string
  projectId: number
  projectName: string
  /** Of the Cards in its Intake. */
  count: number
  opens: { to: 'intake'; projectId: number }
  /** A row of Intake has no Child Runs; here so that the selection treats all rows alike. */
  children: never[]
  childrenToggle: null
}

/** A row of any section of the Desk. */
export type SectionRow = DeskRow | IntakeRow

export function intakeRows(lines: IntakeLine[]): IntakeRow[] {
  return lines.map((line) => ({
    key: `intake-project-${line.project_id}`,
    projectId: line.project_id,
    projectName: line.project_name,
    count: line.count,
    opens: { to: 'intake', projectId: line.project_id },
    children: [],
    childrenToggle: null,
  }))
}

/** All sections for one Project, or for all of them for no Project (`null`). */
export function filterDesk(desk: DeskData, projectId: number | null): DeskData {
  return {
    needs_you: filterByProject(desk.needs_you, projectId),
    in_progress: filterByProject(desk.in_progress, projectId),
    to_review: filterByProject(desk.to_review, projectId),
    intake: filterByProject(desk.intake, projectId),
  }
}

/** The items of one Project, or all of them for no Project (`null`, the default). */
export function filterByProject<T extends { project_id: number }>(
  items: T[],
  projectId: number | null,
): T[] {
  return projectId === null ? items : items.filter((item) => item.project_id === projectId)
}

/**
 * The count on the Desk's nav item, or `null` at zero (or before the Desk is read), when there is
 * none. Counts items of all Projects, whichever the page is filtered to.
 */
export function deskNavCount(items: NeedsYouItem[] | undefined) {
  if (!items || items.length === 0) return null
  const n = items.length
  return { text: String(n), label: `${n} ${n === 1 ? 'item needs' : 'items need'} you` }
}

export const SESSION_LABELS = { needs_input: 'Needs input', ready: 'Ready', working: 'Working' }

/**
 * How a row's state is coloured, as the Board's Card colours a Run: `failed` and `gate` need you,
 * `active` is working, `done` is finished or ready, and `quiet` has no colour: it is waiting its
 * turn, or to review and not ready to merge.
 */
export type RowTone = 'failed' | 'gate' | 'active' | 'done' | 'quiet'

const RUN_TONES: Record<RunState, RowTone> = {
  failed: 'failed',
  cancelled: 'failed',
  at_gate: 'gate',
  asking: 'gate',
  running: 'active',
  at_join: 'active',
  completed: 'done',
  queued: 'quiet',
}

/** The tone of a Run's state. */
export const runTone = (state: RunState): RowTone => RUN_TONES[state]

/**
 * The tone of a Run that needs you. A Completed one does only for not being ready to merge, so it
 * waits on you.
 */
export const needsYouTone = (state: RunState): RowTone =>
  state === 'completed' ? 'gate' : runTone(state)

export const SESSION_TONES: Record<NeedsYouSession['session_state'], RowTone> = {
  needs_input: 'gate',
  ready: 'done',
  working: 'active',
}

/** A Child Run nested under its Parent Run's row. */
export type ChildRow = {
  key: string
  /** The Child Run's own Task, not its Parent's. */
  taskId: number
  taskNumber: number
  taskTitle: string
  /** Its Parent's: a Child Task is always in the same Project. */
  projectId: number
  stateLabel: string
  tone: RowTone
  details: string[]
  opens: { to: 'run'; runId: number }
  /** Of a Queued one: what it waits for; else null. */
  waiting: string | null
}

/** The line under a Parent Run's row that says how its Child Runs are doing, and shows or hides them. */
export type ChildrenToggle = {
  key: string
  /** The Parent Run, which is what is remembered as expanded: a row's key changes with its section. */
  runId: number
  /** "1 Child Run", "5 Child Runs". */
  count: string
  states: ChildStateCount[]
}

/** How many Child Runs are in one state. */
export type ChildStateCount = { label: string; tone: RowTone; count: number }

/** What a row of the Desk shows, and what choosing it opens. */
export type DeskRow = {
  /** Unique across the whole Desk: a Run listed in two sections has a key in each. */
  key: string
  taskId: number
  taskNumber: number
  taskTitle: string
  projectId: number
  projectName: string
  /** The state: the Run's, or the Session's. */
  stateLabel: string
  tone: RowTone
  /** The rest of the line: Track, current Step, Parent. Empty for a Session. */
  details: string[]
  opens: { to: 'run'; runId: number } | { to: 'terminal'; taskId: number }
  /** The Child Runs of a Parent Run's row, shown while its toggle is expanded. */
  children: ChildRow[]
  /** Of a Run with Child Runs; else null. */
  childrenToggle: ChildrenToggle | null
  /**
   * Of an In progress Run: what its running Agent step, or else one of its Child Runs', is doing,
   * and the kind of work; else null.
   */
  activity: (ActivityLine & { kind: ActivityKind }) | null
  /** Of a Queued In progress Run: what it waits for; else null. */
  waiting: string | null
  /** Of a Needs you Run: why it is not ready to merge; else absent. */
  reason?: string
  /**
   * Of an In progress Run whose own Agent step runs: how far it is into its time limit, "42 of 60
   * min", and the time left only once it is near; else absent.
   */
  time?: { used: string; nearLeft: string | null }
  /**
   * Of a Needs you item: how long ago it began to need you, "12 min ago", and that moment as ISO
   * text; absent where that is not known.
   */
  since?: { ago: string; at: string }
}

/**
 * The kind of work an Activity line describes, read from its first word that names one: `edit`
 * writes or changes files, `run` runs commands or tests, `read` reads or searches, and `work` is
 * anything else. It picks the line's icon, and nothing more.
 */
export type ActivityKind = 'edit' | 'run' | 'read' | 'work'

const KIND_STEMS: [Exclude<ActivityKind, 'work'>, string[]][] = [
  ['edit', ['writ', 'rewrit', 'edit', 'updat', 'add', 'creat', 'implement', 'refactor', 'fix', 'renam', 'remov', 'delet', 'chang', 'draft', 'patch', 'modif', 'document']],
  ['run', ['run', 'rerun', 'test', 'retest', 'build', 'rebuild', 'install', 'lint', 'execut', 'compil', 'launch', 'start', 'deploy', 'pytest', 'npm', 'make', 'typecheck', 'benchmark']],
  ['read', ['read', 'investigat', 'search', 'look', 'inspect', 'explor', 'review', 'analy', 'check', 'find', 'scan', 'examin', 'study', 'debug', 'diagnos', 'understand', 'grep', 'compar', 'verif']],
]

/** The kind of work an Activity line describes: its first word that names one decides. */
export function activityKind(line: string): ActivityKind {
  for (const word of line.toLowerCase().match(/[a-z]+/g) ?? []) {
    for (const [kind, stems] of KIND_STEMS) {
      if (stems.some((stem) => word.startsWith(stem))) return kind
    }
  }
  return 'work'
}

/** The sections of the Desk, which scope the keys of their rows. */
type Section = 'needs-you' | 'in-progress' | 'queued' | 'to-review'

const rowKey = (section: Section, runId: number) => `${section}-run-${runId}`

function childRows(parentKey: string, projectId: number, children: ChildRunItem[]): ChildRow[] {
  return children.map((child) => ({
    key: `${parentKey}/run-${child.run_id}`,
    taskId: child.task_id,
    taskNumber: child.task_number,
    taskTitle: child.task_title,
    projectId,
    stateLabel: runListLabel(child.state),
    tone: runTone(child.state),
    details: child.step_key ? [`Step ${child.step_key}`] : [],
    opens: { to: 'run', runId: child.run_id },
    waiting: child.state === 'queued' ? queuedShort(child.queued_for) : null,
  }))
}

/** The order of the states in a toggle's line: what needs you comes first. */
const TONE_ORDER: RowTone[] = ['failed', 'gate', 'active', 'quiet', 'done']

/** How many Child Runs there are in all and in each state present, what needs you first. */
export function childrenSummary(
  children: Pick<ChildRow, 'stateLabel' | 'tone'>[],
): Pick<ChildrenToggle, 'count' | 'states'> {
  const states = new Map<string, ChildStateCount>()
  for (const { stateLabel: label, tone } of children) {
    const state = states.get(label)
    if (state) state.count += 1
    else states.set(label, { label, tone, count: 1 })
  }
  return {
    count: `${children.length} Child ${children.length === 1 ? 'Run' : 'Runs'}`,
    // Sorting is stable: states of one tone stay in the order they first appear.
    states: [...states.values()].sort(
      (a, b) => TONE_ORDER.indexOf(a.tone) - TONE_ORDER.indexOf(b.tone),
    ),
  }
}

function runDetails(item: {
  track: string | null
  step_key: string | null
  track_from?: string | null
  track_to?: string | null
}) {
  const details = []
  if (item.track_to) {
    // A Track change waiting on you shows the Track it would leave and the one it would move to.
    details.push(`${item.track_from ?? 'untriaged'} → ${item.track_to} Track`)
  } else if (item.track) {
    details.push(`${item.track} Track`)
  }
  if (item.step_key) details.push(`Step ${item.step_key}`)
  return details
}

/** A row of a Run item of any section, with the details it is given. */
function runRow(
  section: Section,
  item: NeedsYouRun | InProgressRun | ToReviewRun,
  details: string[],
): DeskRow {
  const key = rowKey(section, item.run_id)
  const children = childRows(key, item.project_id, item.children)
  return {
    key,
    taskId: item.task_id,
    taskNumber: item.task_number,
    taskTitle: item.task_title,
    projectId: item.project_id,
    projectName: item.project_name,
    stateLabel: runListLabel(item.state),
    tone: runTone(item.state),
    details: item.parent_title ? [`Under ${item.parent_title}`, ...details] : details,
    opens: { to: 'run', runId: item.run_id } as const,
    children,
    childrenToggle:
      children.length > 0
        ? { key: `${key}/children`, runId: item.run_id, ...childrenSummary(children) }
        : null,
    activity: null,
    waiting: null,
  }
}

/** How long ago an item began to need you, as a row shows it; nothing where that is not known. */
function sinceField(at: string | null | undefined, now: number): Pick<DeskRow, 'since'> {
  return at ? { since: { ago: `${duration(now - Date.parse(at))} ago`, at } } : {}
}

/** Rows of Needs you, in the order given, each saying how long ago it began to need you. */
export function deskRows(items: NeedsYouItem[], now: number = Date.now()): DeskRow[] {
  return items.map((item): DeskRow => {
    const since = sinceField(item.needs_you_since, now)
    if (item.kind === 'session') {
      return {
        key: `needs-you-session-${item.task_id}`,
        taskId: item.task_id,
        taskNumber: item.task_number,
        taskTitle: item.task_title,
        projectId: item.project_id,
        projectName: item.project_name,
        stateLabel: `Session: ${SESSION_LABELS[item.session_state]}`,
        tone: SESSION_TONES[item.session_state],
        details: item.parent_title ? [`Under ${item.parent_title}`] : [],
        opens: { to: 'terminal', taskId: item.task_id },
        children: [],
        childrenToggle: null,
        activity: null,
        waiting: null,
        ...since,
      }
    }
    // cdeck's own Step for a suggestion says nothing its question doesn't.
    const details = runDetails(item.suggestion ? { ...item, step_key: null } : item)
    if (item.parent_run_id !== null) {
      details.push(`Child of ${item.parent_task_title ?? `Run ${item.parent_run_id}`}`)
    }
    if (item.dropped_blocker_id != null) {
      details.push(`Blocker ${namedTask(item.dropped_blocker_number, item.dropped_blocker_title)} dropped`)
    }
    const row = {
      ...runRow('needs-you', item, details),
      ...since,
      ...(item.merge_reason && { reason: plainReason(item.merge_reason) }),
      // Only its verdict puts a Completed Run here.
      tone: needsYouTone(item.state),
      ...(item.state === 'completed' && { stateLabel: 'Not ready to merge' }),
      ...(item.suggestion && { stateLabel: item.suggestion.question }),
    }
    return item.has_questions ? { ...row, stateLabel: 'Has questions' } : row
  })
}

/**
 * The title that leads an Activity line taken from a Child Run, so that it's clear whose it is: only
 * while two or more are Running, as the one Running row says it otherwise.
 */
function activityLead(item: InProgressRun): string | null {
  if (item.children.filter((child) => child.state === 'running').length < 2) return null
  return item.children.find((child) => child.run_id === item.activity_run_id)?.task_title ?? null
}

/** The row of an In progress item in the section it is listed under, with its waiting and Activity lines. */
function progressRow(section: Section, item: InProgressRun, now: number): DeskRow {
  const row = runRow(section, item, runDetails(item))
  const waiting = item.state === 'queued' ? queuedShort(item.queued_for, item.held_by) : null
  const line = activityLine(
    item.activity_line
      ? { state: 'running', activity_line: item.activity_line, activity_at: item.activity_at }
      : undefined,
    now,
  )
  const lead = activityLead(item)
  // The kind is read from the line alone: a title may name another kind of work.
  const activity = line && {
    ...line,
    line: lead ? `${lead}: ${line.line}` : line.line,
    kind: activityKind(line.line),
  }
  const running = item.attempt_started_at
    ? runningTime(item.attempt_started_at, item.time_limit_minutes, now)
    : null
  const time = running ? { used: running.short, nearLeft: running.near ? running.left : null } : undefined
  return { ...row, activity, waiting, ...(time && { time }) }
}

/**
 * Rows of In progress: the items whose Run is Running or At a Join, in the order given. One whose
 * Agent step has an Activity line shows it with the kind of work it describes, on a line of its
 * own under the details. A Parent Run At a Join stays here even when its Child Runs are Queued.
 */
export function inProgressRows(items: InProgressRun[], now: number = Date.now()): DeskRow[] {
  return items
    .filter((item) => item.state !== 'queued')
    .map((item) => progressRow('in-progress', item, now))
}

/** Rows of Queued: the items whose Run is Queued, each saying what it waits for on a line of its own. */
export function queuedRows(items: InProgressRun[], now: number = Date.now()): DeskRow[] {
  return items
    .filter((item) => item.state === 'queued')
    .map((item) => progressRow('queued', item, now))
}

/**
 * Rows of To review: each says whether a Pull request is open. A Run that is ready to merge says
 * so, in the finished tone; any other has no colour.
 */
export function toReviewRows(items: ToReviewRun[]): DeskRow[] {
  return items.map((item) => {
    const details = runDetails(item)
    if (item.pull_request_url) details.push('Pull request open')
    const row = runRow('to-review', item, details)
    return item.ready
      ? { ...row, stateLabel: 'Ready to merge' }
      : { ...row, tone: 'quiet' as const }
  })
}

/** A stop of the selection: a row, which opens something, or the toggle of a Parent's Child Runs. */
export type Selectable =
  | { key: string; opens: SectionRow['opens'] }
  | { key: string; togglesChildrenOf: number }

/**
 * What the selection moves through, in the order shown: each row, then its toggle, then its Child
 * Runs while the Parent Run is one of the `expanded`. Nothing of a folded section.
 */
export function selectableRows(
  sections: SectionRow[][],
  expanded: ReadonlySet<number>,
  /** Whether each section, by position, is folded: its stops are left out. */
  folded: readonly boolean[] = [],
): Selectable[] {
  return sections.filter((_, i) => !folded[i]).flat().flatMap((row): Selectable[] => {
    const toggle = row.childrenToggle
    if (!toggle) return [row]
    const stops = [row, { key: toggle.key, togglesChildrenOf: toggle.runId }]
    return expanded.has(toggle.runId) ? [...stops, ...row.children] : stops
  })
}

/**
 * The selection once this Parent Run's Child Runs are hidden: its toggle if it was on one of them,
 * or else as it was.
 */
export function selectionAfterCollapse(
  sections: SectionRow[][],
  selected: string | null,
  runId: number,
): string | null {
  const row = sections
    .flat()
    .find(
      (candidate) =>
        candidate.childrenToggle?.runId === runId &&
        candidate.children.some((child) => child.key === selected),
    )
  return row?.childrenToggle?.key ?? selected
}

/** Whether a row opens the Run with this id, as the one shown in the middle pane does. */
export function opensRun(opens: SectionRow['opens'], runId: number | null): boolean {
  return opens.to === 'run' && opens.runId === runId
}

/**
 * The selection once the section at `index` is folded: as it was, unless it was on a stop of that
 * section, and then the first stop of the open sections after it, or null if there is none.
 * `folded` says which sections are folded, this one not yet included.
 */
export function selectionAfterSectionFold(
  sections: SectionRow[][],
  folded: readonly boolean[],
  index: number,
  selected: string | null,
  expanded: ReadonlySet<number>,
): string | null {
  if (selected === null) return null
  const inside = selectableRows([sections[index]], expanded)
  if (!inside.some((stop) => stop.key === selected)) return selected
  const after = selectableRows(
    sections.slice(index + 1),
    expanded,
    folded.slice(index + 1),
  )
  return after[0]?.key ?? null
}

/** Whether the Run with this id is open in one of these rows, or in the Child Runs of one. */
export function rowsContainOpenRun(rows: SectionRow[], runId: number | null): boolean {
  return rows.some(
    (row) => opensRun(row.opens, runId) || row.children.some((child) => opensRun(child.opens, runId)),
  )
}
