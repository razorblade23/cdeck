/** The Project whose board was last shown, which the board opens on. */

import type { Project } from './api'

const KEY = 'cdeck.lastProjectId'

export function readLastProjectId(): number | null {
  const raw = localStorage.getItem(KEY)
  return raw === null ? null : Number(raw)
}

export function rememberProject(id: number) {
  localStorage.setItem(KEY, String(id))
}

/**
 * The Project to go by: the one with `lastId`, or else the first, as when that one is archived or
 * none was remembered. Null with no Projects.
 */
export function pickProject(projects: Project[], lastId: number | null): Project | null {
  return projects.find((p) => p.id === lastId) ?? projects[0] ?? null
}
