import type { StarterSkill } from './api'

/** The key of Claude Code, whose Starter skills there were before they were kept per Agent. */
export const CLAUDE_CODE_KEY = 'claude-code'

/**
 * The names of the Starter skills a Start offers: those of this Agent, global or of the
 * Project, each name once.
 */
export function offeredSkills(saved: StarterSkill[], agent: string, projectId: number): string[] {
  const offered = saved.filter(
    (s) => s.agent === agent && (s.project_id === null || s.project_id === projectId),
  )
  return [...new Set(offered.map((s) => s.name))]
}

/** The names of the Agent's Starter skills in one section: global with no Project id. */
export function switchedOn(saved: StarterSkill[], agent: string, projectId: number | null) {
  return new Set(
    saved.filter((s) => s.agent === agent && s.project_id === projectId).map((s) => s.name),
  )
}
