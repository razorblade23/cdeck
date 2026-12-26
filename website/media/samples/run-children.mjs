// Pantry with a Parent Task whose Child Tasks are ready to be carried out, and one that builds on
// another. No Session is open, so that Run children leaves none of them out.
import { setUp } from '../seed.mjs'
import { files, makeTasks, STOCK_PARTS } from './sessions.mjs'

export async function seed(place) {
  const { call, project, task, tasks } = await setUp(place, { files: files() })
  await makeTasks(task)
  for (const title of STOCK_PARTS) await call('POST', `tasks/${tasks[title]}/labels`, { name: 'ready-for-agent' })
  await call('POST', `tasks/${tasks[STOCK_PARTS[2]]}/blockers`, { blocker_id: tasks[STOCK_PARTS[0]] })
  return { project, tasks }
}
