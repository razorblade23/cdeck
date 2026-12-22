/** What the Project form holds, and whether any of it would be lost by leaving. */

// The `.ts` extension lets node's test runner load this file.
import type { Project } from './api'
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
 * Whether the form holds a change that is not saved: something that is neither as it was opened or
 * last saved (`start`), nor as the Project has it now. The Project may change elsewhere while the
 * form is open, which is no change of yours.
 */
export function isUnsaved(
  now: FormContents,
  start: FormContents,
  project: Project | undefined,
): boolean {
  const saved = savedContents(project)
  const differs = (key: keyof FormContents, from: FormContents) =>
    JSON.stringify(now[key]) !== JSON.stringify(from[key])
  return (Object.keys(start) as (keyof FormContents)[]).some(
    (key) => differs(key, start) && differs(key, saved),
  )
}
