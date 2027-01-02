/** What the Project form holds, and whether any of it would be lost by leaving. */

// The `.ts` extension lets node's test runner load this file.
import type { Project, ProjectUpdate } from './api'
import { areasBody, draftsFromAreas } from './areas.ts'
import { projectColour } from './colour.ts'
import { draftsFromKinds, kindsBody } from './kinds.ts'
import type { FormLists } from './projectDraft'
import { draftsFromTracks, tracksBody } from './tracksEditor.ts'

/** The settings of the form that are one value each, as it holds them: '' for none. */
type Settings = {
  name: string
  workingDir: string
  githubRepo: string
  colour: string
  parallelSessions: boolean
  mergeMethod: string
  mergeWithoutYou: boolean
  waitForChecks: boolean
  triageWorkflow: string
}

/** All the form holds, its three lists as they would be sent. */
export type FormContents = Settings & {
  kinds: ReturnType<typeof kindsBody>
  areas: ReturnType<typeof areasBody>
  tracks: ReturnType<typeof tracksBody>
}

export function formContents({ kinds, areas, rules, ...settings }: Settings & FormLists): FormContents {
  return {
    ...settings,
    kinds: kindsBody(kinds),
    areas: areasBody(areas),
    tracks: tracksBody(rules),
  }
}

/** What the form opens with: the Project as saved, or nothing for a new one. */
export const savedContents = (project: Project | undefined): FormContents =>
  formContents({
    name: project?.name ?? '',
    workingDir: project?.working_dir ?? '',
    githubRepo: project?.github_repo ?? '',
    colour: project ? projectColour(project) : '',
    parallelSessions: project?.parallel_sessions ?? false,
    mergeMethod: project?.merge_method ?? 'merge',
    mergeWithoutYou: project?.merge_without_you ?? false,
    waitForChecks: project?.wait_for_checks ?? true,
    triageWorkflow: project?.triage_workflow ?? '',
    kinds: draftsFromKinds(project?.kinds ?? []),
    areas: draftsFromAreas(project?.areas ?? []),
    rules: draftsFromTracks(project?.tracks ?? []),
  })

/**
 * The settings of the form that are changed and not saved: neither as they were opened or last
 * saved (`start`), nor as the Project has them now. The Project may change elsewhere while the
 * form is open, which is no change of yours.
 */
function unsavedSettings(
  now: FormContents,
  start: FormContents,
  project: Project | undefined,
): (keyof FormContents)[] {
  const saved = savedContents(project)
  const differs = (key: keyof FormContents, from: FormContents) =>
    JSON.stringify(now[key]) !== JSON.stringify(from[key])
  return (Object.keys(start) as (keyof FormContents)[]).filter(
    (key) => differs(key, start) && differs(key, saved),
  )
}

/** Whether the form holds a change that is not saved. */
export const isUnsaved = (
  now: FormContents,
  start: FormContents,
  project: Project | undefined,
): boolean => unsavedSettings(now, start, project).length > 0

const repoBody = (githubRepo: string) => githubRepo.trim() || null

/** A new Project, as the form holds it. */
export const newProject = (now: FormContents) => ({
  name: now.name,
  working_dir: now.workingDir,
  github_repo: repoBody(now.githubRepo),
})

/** How the Project API takes each setting. */
const AS_SENT: { [Key in keyof FormContents]: (now: FormContents) => ProjectUpdate } = {
  name: (now) => ({ name: now.name }),
  workingDir: (now) => ({ working_dir: now.workingDir }),
  githubRepo: (now) => ({ github_repo: repoBody(now.githubRepo) }),
  colour: (now) => ({ colour: now.colour }),
  parallelSessions: (now) => ({ parallel_sessions: now.parallelSessions }),
  mergeMethod: (now) => ({ merge_method: now.mergeMethod }),
  mergeWithoutYou: (now) => ({ merge_without_you: now.mergeWithoutYou }),
  waitForChecks: (now) => ({ wait_for_checks: now.waitForChecks }),
  triageWorkflow: (now) => ({ triage_workflow: now.triageWorkflow || null }),
  kinds: (now) => ({ kinds: now.kinds }),
  areas: (now) => ({ areas: now.areas }),
  tracks: (now) => ({ tracks: now.tracks }),
}

/**
 * What a save of the form sends: only what is changed and not saved. So a later save of a form
 * that stays open never puts an old value back over one changed elsewhere meanwhile.
 */
export const unsavedChanges = (
  now: FormContents,
  start: FormContents,
  project: Project,
): ProjectUpdate =>
  Object.assign({}, ...unsavedSettings(now, start, project).map((key) => AS_SENT[key](now)))

/**
 * What the form counts as last saved once its three lists have been replaced, by a Draft's or by
 * the saved ones: the Project's own lists. A Draft may propose the very lists the form opened with
 * after they were changed elsewhere, and that is a change to save.
 */
export function startWithSavedLists(start: FormContents, project: Project): FormContents {
  const { kinds, areas, tracks } = savedContents(project)
  return { ...start, kinds, areas, tracks }
}
