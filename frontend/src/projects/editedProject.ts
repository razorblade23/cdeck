/** The Project that Edit project is open for, which stays the same one when it is archived. */

import type { Project } from './api'

/**
 * The Project with `id`: from the Projects list, else from the archived list, else as `lastSeen`,
 * which bridges the moment before the archived list arrives. Null with no `id`, and never another
 * Project.
 */
export function editedProject(
  id: number | null,
  projects: Project[],
  archived: Project[] | undefined,
  lastSeen: Project | null,
): Project | null {
  const isIt = (p: Project) => p.id === id
  return (
    projects.find(isIt) ?? archived?.find(isIt) ?? (lastSeen && isIt(lastSeen) ? lastSeen : null)
  )
}
