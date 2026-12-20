import type { components } from '../api/schema'

export type StartingPoint = components['schemas']['StartingPointRead']

/** One thing New Workflow can start from; a `null` template is the minimal file. */
export type StartChoice = {
  template: components['schemas']['WorkflowCreate']['template']
  label: string
  description: string
  /** What it needs, one line each, for the Starting points that need anything. */
  needs: string[]
}

export const MINIMAL_FILE: StartChoice = {
  template: null,
  label: 'Minimal file',
  description: 'A valid file of one Notify step.',
  needs: [],
}

/** What a Starting point needs, in words. */
export function needLines(needs: StartingPoint['needs']): string[] {
  return [
    ...needs.skills.map((skill) => `Skill ${skill}`),
    ...(needs.parallel_sessions ? ['Parallel Sessions'] : []),
    ...needs.grants.map((grant) => `Grant ${grant}`),
  ]
}

/** The Minimal file, then every Starting point as served, each with its description and needs. */
export function startChoices(points: StartingPoint[]): StartChoice[] {
  return [
    MINIMAL_FILE,
    ...points.map((point) => ({
      template: point.id as StartChoice['template'],
      label: point.id,
      description: point.description,
      needs: needLines(point.needs),
    })),
  ]
}

/** A Project of those chosen, with the skills listed for it, or `null` where they are not known. */
export type ProjectNeeds = {
  name: string
  parallelSessions: boolean
  skills: Set<string> | null
}

/**
 * What the Starting point needs that the Projects chosen lack, as warnings. Nothing here refuses
 * the file: a need can be met afterwards. A Grant is not a need to meet, the file defines it.
 */
export function needWarnings(point: StartingPoint | undefined, projects: ProjectNeeds[]): string[] {
  if (!point) return []
  const warnings: string[] = []
  if (point.needs.parallel_sessions) {
    const off = projects.filter((p) => !p.parallelSessions).map((p) => p.name)
    if (off.length > 0) warnings.push(`Parallel Sessions is off for ${list(off)}.`)
  }
  for (const skill of point.needs.skills) {
    const lacking = projects.filter((p) => p.skills && !p.skills.has(skill)).map((p) => p.name)
    if (lacking.length > 0) warnings.push(`Skill ${skill} is not listed for ${list(lacking)}.`)
  }
  return warnings
}

const list = (names: string[]) => names.join(', ')
