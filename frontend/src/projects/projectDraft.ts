/**
 * What Edit project does with a Project Draft, the Kinds, Areas and Tracks an Agent proposes
 * (ADR-0065), as pure functions. A `ProjectDraft` is that; the unsaved rows of the form are the
 * `KindDraft`, `AreaDraft` and `RuleDraft`.
 */

// The `.ts` extension lets node's test runner load this file.
import { DEFAULT_PRIORITY, PRIORITY_WORDS } from '../tasks/priority.ts'
import { namedTask } from '../tasks/taskNumber.ts'
import type { components } from '../api/schema'
import { NEWER_DRAFT_NOTICE, saveThenDiscard, type DraftSaved } from '../workflows/draftSave.ts'
import { areasChanged, draftsFromAreas, type AreaBody, type AreaDraft } from './areas.ts'
import { draftsFromKinds, kindsChanged, type KindBody, type KindDraft } from './kinds.ts'
import { nextKey } from './orderedList.ts'
import {
  draftsFromTracks,
  neverMatchLines,
  ruleText,
  tracksChanged,
  type RuleDraft,
  type TrackBody,
} from './tracksEditor.ts'

export type ProjectDraft = components['schemas']['ProjectDraftRead']
export type ProjectDraftSummary = components['schemas']['ProjectDraftSummaryRead']

/** The three lists of a saved Project, or of a Draft. */
type SavedLists = { kinds: KindBody[]; areas: AreaBody[]; tracks: TrackBody[] }

/** The three lists as Edit project holds them. */
export type FormLists = { kinds: KindDraft[]; areas: AreaDraft[]; rules: RuleDraft[] }

/**
 * The Draft's lists as unsaved rows of the form. Their keys are past those of `current`, so that
 * no row is taken for one it replaces.
 */
export function openedLists(draft: SavedLists, current: FormLists): FormLists {
  const after = <T extends { key: number }>(rows: T[], taken: { key: number }[]) =>
    rows.map((row, i) => ({ ...row, key: nextKey(taken) + i }))
  return {
    kinds: after(draftsFromKinds(draft.kinds), current.kinds),
    areas: after(draftsFromAreas(draft.areas), current.areas),
    rules: after(draftsFromTracks(draft.tracks), current.rules),
  }
}

/** Whether any of the form's three lists is not what the Project has saved. */
export const listsChanged = (lists: FormLists, saved: SavedLists) =>
  kindsChanged(lists.kinds, saved.kinds) ||
  areasChanged(lists.areas, saved.areas) ||
  tracksChanged(lists.rules, saved.tracks)

const STALE =
  'The Kinds, Areas or Tracks have changed since this Draft was written, and saving it would replace those changes.'

/** What to ask before a Draft is opened, or null where there is nothing to ask. */
export function openQuestion(
  projectName: string,
  { stale, replaces }: { stale: boolean; replaces: boolean },
): string | null {
  const parts = [
    stale && STALE,
    replaces &&
      `Opening it replaces your unsaved changes to the Kinds, Areas and Tracks of "${projectName}".`,
  ].filter(Boolean)
  return parts.length === 0 ? null : `${parts.join(' ')} Open it anyway?`
}

/**
 * Whether the lists changed since the Draft was written. Its version tells even where the summary
 * couldn't be read; the summary, where the Project here is not up to date.
 */
export const isStale = (read: ReadDraft, saved: { lists_version: string }) =>
  read.draft.version !== saved.lists_version || (read.summary?.stale ?? false)

/** `opened`: the form's lists were opened from this Draft, and go back to the saved ones. */
export const discardQuestion = (projectName: string, opened: boolean) =>
  `Discard the Draft of the Kinds, Areas and Tracks of "${projectName}"? The Draft can't be brought back. The Project is left as it is.` +
  (opened ? ' The three lists in this form go back to the saved ones, with your changes to them lost.' : '')

export type ListView = {
  list: 'Kinds' | 'Areas' | 'Tracks'
  lines: { label: string; items: string[] }[]
  changed: { name: string; before: string; after: string }[]
}

export type DraftSummaryView = {
  /** Only the lists that differ. */
  lists: ListView[]
  /** Why a save would be refused now. */
  blocks: string[]
  neverMatch: string[]
  movesHeading: string
  moves: string[]
  stale: boolean
  /** The three lists are the Project's own. */
  empty: boolean
}

const workflowText = (workflow: string) => workflow || 'none picked'

/** Both sides of a change, or the one value where it stays. */
const changeText = (before: string, after: string) =>
  before === after ? `${after} (unchanged)` : `${before} → ${after}`

function trackText(track: TrackBody): string {
  const [rule] = draftsFromTracks([track])
  const priority =
    rule.priority === DEFAULT_PRIORITY ? '' : `, Priority ${PRIORITY_WORDS[rule.priority]}`
  const starts = rule.startWhenTakenOn ? ', starts when taken on' : ''
  const merges = rule.mergeWithoutYou ? ', may merge without you' : ''
  return `${ruleText(rule)} → ${workflowText(rule.workflow)}${priority}${starts}${merges}`
}

/** The Priority of the Track of that name: Normal where the list has no such Track or gives none. */
function priorityOf(tracks: TrackBody[], name: string): string {
  return PRIORITY_WORDS[tracks.find((track) => track.name === name)?.priority ?? DEFAULT_PRIORITY]
}

/** The changed entries of a list, each as it was and as it becomes. */
function changedEntries<T extends { name: string }>(
  names: string[],
  saved: T[],
  proposed: T[],
  text: (entry: T) => string,
) {
  const describe = (entries: T[], name: string) => {
    const entry = entries.find((e) => e.name === name)
    return entry ? text(entry) : ''
  }
  return names.map((name) => ({
    name,
    before: describe(saved, name),
    after: describe(proposed, name),
  }))
}

export function draftSummaryView(
  saved: SavedLists,
  draft: SavedLists,
  summary: ProjectDraftSummary,
): DraftSummaryView {
  const description = (entry: { description: string }) => entry.description || 'no description'
  const view = (
    list: ListView['list'],
    changes: ProjectDraftSummary['kinds'],
    changed: ListView['changed'],
  ): ListView => ({
    list,
    lines: [
      { label: 'Added', items: changes.added },
      { label: 'Removed', items: changes.removed },
      { label: 'Moved', items: changes.moved },
    ].filter((line) => line.items.length > 0),
    changed,
  })
  const tracks = view(
    'Tracks',
    summary.tracks,
    changedEntries(summary.tracks.changed, saved.tracks, draft.tracks, trackText),
  )
  tracks.lines.push(
    ...[
      {
        label: 'Priority changed',
        items: summary.priorities_changed.map(
          (name) => `${name}: ${priorityOf(saved.tracks, name)} → ${priorityOf(draft.tracks, name)}`,
        ),
      },
      { label: 'Start when taken on, turned on', items: summary.starts_on },
      { label: 'Start when taken on, turned off', items: summary.starts_off },
      { label: 'May merge without you, turned on', items: summary.merges_on },
      { label: 'May merge without you, turned off', items: summary.merges_off },
    ].filter((line) => line.items.length > 0),
  )
  const lists = [
    view(
      'Kinds',
      summary.kinds,
      changedEntries<{ name: string; description: string }>(
        summary.kinds.changed,
        saved.kinds,
        draft.kinds,
        description,
      ),
    ),
    view(
      'Areas',
      summary.areas,
      changedEntries(summary.areas.changed, saved.areas, draft.areas, description),
    ),
    tracks,
  ].filter((one) => one.lines.length > 0 || one.changed.length > 0)
  const count = summary.moves.length
  return {
    lists,
    blocks: summary.blocks_save,
    neverMatch: neverMatchLines(draft.tracks, summary.never_match).map((line) => line.text),
    movesHeading: `Moves ${count} waiting ${count === 1 ? 'Task' : 'Tasks'}`,
    moves: summary.moves.map(
      (move) =>
        `${namedTask(move.task_number, move.title)}: ${changeText(move.from_track, move.to_track)}, Workflow ` +
        changeText(workflowText(move.from_workflow), workflowText(move.to_workflow)),
    ),
    stale: summary.stale,
    empty: lists.length === 0,
  }
}

const reasonOf = (failure: unknown) => (failure as { reason?: string } | null)?.reason

export type ReadDraft = {
  draft: ProjectDraft
  summary: ProjectDraftSummary | null
  summaryFailure: string | null
}

/**
 * The Draft with its summary, or null where there is none. The summary is of whatever Draft the
 * Project has as it is asked, so the Draft is read again after it, lest a newer one's summary is
 * shown as an older one's.
 */
export async function readDraftAndSummary(
  getDraft: () => Promise<ProjectDraft>,
  getSummary: () => Promise<ProjectDraftSummary>,
): Promise<ReadDraft | null> {
  try {
    let draft = await getDraft()
    for (let tries = 0; tries < 3; tries++) {
      let summary: ProjectDraftSummary | null = null
      let summaryFailure: string | null = null
      try {
        summary = await getSummary()
      } catch (failure) {
        summaryFailure = failure instanceof Error ? failure.message : String(failure)
      }
      const after = await getDraft()
      if (after.created_at === draft.created_at) return { draft, summary, summaryFailure }
      draft = after
    }
    return { draft, summary: null, summaryFailure: 'The Draft kept changing while it was read.' }
  } catch (failure) {
    if (reasonOf(failure) === 'no_project_draft') return null
    throw failure
  }
}

type SavedProject = { tracks_never_match: unknown[] }

/**
 * A save of Edit project, and then, where a Draft was opened, `discard` of that Draft alone. One
 * that is already gone (`no_project_draft`) counts as discarded.
 */
export async function saveOpened<T extends SavedProject>(
  save: () => Promise<T>,
  discard: (() => Promise<void>) | null,
): Promise<DraftSaved<T>> {
  return saveThenDiscard(save, async () => {
    try {
      await discard?.()
    } catch (failure) {
      if (reasonOf(failure) !== 'no_project_draft') throw failure
    }
  })
}

/** What a save of Edit project leaves to say, each to be shown. */
export function savedOutcome(outcome: DraftSaved<SavedProject>): string[] {
  return [
    outcome.written.tracks_never_match.length > 0 &&
      'Saved, but some Tracks can never match. See the warning under Tracks.',
    outcome.newerDraft && NEWER_DRAFT_NOTICE,
    outcome.discardFailure !== null &&
      `Saved, but the Draft could not be discarded: ${outcome.discardFailure}`,
  ].filter((notice) => typeof notice === 'string')
}

const HASH = /^#project-draft-([1-9]\d*)$/

/** The Project of a tapped Notification of a Draft, from the address of a window it opened. */
export function projectIdOfDraftHash(hash: string): number | null {
  const match = HASH.exec(hash)
  return match ? Number(match[1]) : null
}
