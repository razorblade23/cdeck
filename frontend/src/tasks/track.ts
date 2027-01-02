import { runListLabel, type RunState } from '../workflows/runStates.ts'
import type { Task } from './api'

export type Track = NonNullable<Task['track']>

/** What a Card shows for a Task's Track: its name, or `untriaged` without one. */
export function trackLabel(task: Pick<Task, 'track'>): string {
  return task.track ?? 'untriaged'
}

/** What a Track's chip wears: a state's colour, or none, with a light on its edge for `running`. */
export type TrackTone = 'needs-you' | 'running' | 'working' | 'failed' | 'untriaged' | 'quiet'

/** The chip's words where the Assessment waits for you to Dispatch it. */
export const WAITS_FOR_DISPATCH = 'Waits for your Dispatch'

const RUN_TONES: Partial<Record<RunState, TrackTone>> = {
  at_gate: 'needs-you',
  asking: 'needs-you',
  running: 'running',
  at_join: 'working',
  queued: 'working',
  failed: 'failed',
}

/**
 * The state the Track's chip shows, with its words for the tooltip: that of the Task's latest Run
 * where it is unfinished or Failed, else whether the Assessment waits for your Dispatch, else
 * whether there is a Track at all. `latest` is the state of the Run its Run line shows, undefined
 * until that is read or where there is none; `offersRun` is whether the Card has `▷ Run`.
 */
export function trackState(
  task: Pick<Task, 'track' | 'track_awaits_dispatch' | 'has_unfinished_run'>,
  latest: RunState | undefined,
  offersRun: boolean,
): { tone: TrackTone; words: string } {
  const ofRun = latest && RUN_TONES[latest]
  if (ofRun) {
    return { tone: ofRun, words: latest === 'failed' ? 'Last Run Failed' : runListLabel(latest) }
  }
  if (task.track_awaits_dispatch && offersRun) {
    return { tone: 'needs-you', words: WAITS_FOR_DISPATCH }
  }
  if (task.track === null) return { tone: 'untriaged', words: 'Untriaged' }
  if (latest) return { tone: 'quiet', words: `Last Run ${runListLabel(latest)}` }
  return { tone: 'quiet', words: task.has_unfinished_run ? 'Has an unfinished Run' : 'No Run yet' }
}

/** The Assessment in a line: Kind · Effort · Areas, or null while it is untriaged. */
export function assessmentText(
  assessment: { kind: string | null; effort: string | null; areas: string[] } | null,
): string | null {
  if (assessment === null || assessment.kind === null || assessment.effort === null) return null
  const { kind, effort, areas } = assessment
  return [kind, effort, ...(areas.length > 0 ? [areas.join(', ')] : [])].join(' · ')
}

/**
 * The rule that matched, by its place in the Project's Tracks (the server counts from 0, the page
 * from 1) and its name, which is the Track's. Null where no rule matched, as for an untriaged Task.
 */
export function matchedRuleText(track: string | null, place: number | null | undefined): string | null {
  if (track === null || place === null || place === undefined) return null
  return `rule ${place + 1}, ${track}`
}

/** The Assessment of a Card with the Track it leads to; null for an untriaged Task. */
export function cardAssessment(
  task: Pick<Task, 'kind' | 'effort' | 'areas' | 'track' | 'track_place'>,
): { assessment: string; track: string; rule: string | null } | null {
  const assessment = assessmentText(task)
  if (assessment === null || task.track == null) return null
  return { assessment, track: task.track, rule: matchedRuleText(task.track, task.track_place) }
}

/**
 * Who set the Assessment and why, as a Run page and a Card say it: Triage's reason, the Escalate's,
 * or "you changed the Assessment". The reason is text from an Agent or from you, shown as such.
 */
export function assessmentWhy(source: string | null, reason: string | null): string | null {
  if (source === null) return null
  const by =
    source === 'you' ? 'You changed the Assessment' : source === 'escalation' ? 'Escalate' : 'Triage'
  return reason ? `${by}: ${reason}` : by
}

/** Where the Assessment came from, with the reason; null for a Task without one. */
export function trackSourceText(
  task: Pick<
    Task,
    | 'track'
    | 'assessment_source'
    | 'assessment_reason'
    | 'assessment_run_id'
    | 'track_awaits_dispatch'
  >,
): string | null {
  if (task.track == null || task.assessment_source == null) return null
  const who =
    task.assessment_source === 'you'
      ? 'you'
      : `${task.assessment_source} in Run #${task.assessment_run_id}`
  const set = task.assessment_reason ? `Set by ${who}: ${task.assessment_reason}` : `Set by ${who}`
  // Some Assessments start no Run (a local Backend's, ADR-0028; a Track that does not start when
  // taken on, ADR-0082): the Card says it is waiting on you, and the Run's note says why.
  return task.track_awaits_dispatch
    ? `${set}. It is waiting for your Dispatch (▷ Run)`
    : set
}

/** Why the Assessment can't be changed now, or null where it can: not while a Run is unfinished. */
export function overrideRefusal(task: Pick<Task, 'has_unfinished_run'>): string | null {
  return task.has_unfinished_run
    ? 'The Task has an unfinished Run. Change its Assessment when the Run ends.'
    : null
}

/** What the Assessment form holds: a Task with none starts at the common case. */
export type AssessmentDraft = { kind: string; effort: string; areas: string[]; reason: string }

export function assessmentDraft(task: Pick<Task, 'kind' | 'effort' | 'areas'>): AssessmentDraft {
  return {
    kind: task.kind ?? 'technical',
    effort: task.effort ?? 'small',
    areas: task.areas,
    reason: '',
  }
}

/** An Area ticked or unticked; the list keeps the order of the Project's Areas. */
export function toggleArea(areas: string[], choices: string[], name: string): string[] {
  const next = areas.includes(name) ? areas.filter((area) => area !== name) : [...areas, name]
  return choices.filter((choice) => next.includes(choice))
}

/**
 * What the form sends: the Assessment and a reason trimmed, or null when left empty. Areas the
 * Project no longer has are dropped, so that a save is not refused for what the form can't show.
 */
export function assessmentRequest(draft: AssessmentDraft, choices: string[]) {
  return {
    kind: draft.kind,
    effort: draft.effort,
    areas: draft.areas.filter((area) => choices.includes(area)),
    reason: draft.reason.trim() || null,
  }
}
