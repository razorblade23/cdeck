// The first day, a minute later: the same Project with its first Task, not started yet.
import { FIRST, seed as withProject } from './first-project.mjs'

export async function seed(place) {
  const { call, project } = await withProject(place)
  await call('POST', `projects/${project}/tasks`, { ...FIRST, column: 'next' })
  return { project }
}
