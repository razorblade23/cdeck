// The first day: Pantry added as a new Project is, with nothing set up and an empty Board. The
// samples `first-*` have the default WIP limit (make.sh).
import { execFileSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'

import { api } from '../seed.mjs'

export const FIRST = {
  title: 'Show cooking times in hours and minutes',
  body: 'A stew says `150 min`. It should say `2 h 30 min`. Under an hour it stays in minutes, and a full hour has no minutes: `1 h`.',
}

export async function seed({ url, root }) {
  const call = api(url)
  const repository = join(root, 'home/projects/pantry')
  writeFileSync(join(repository, 'README.md'), '# Pantry\n')
  for (const args of [['init', '-q'], ['add', '-A'], ['commit', '-qm', 'Pantry']])
    execFileSync('git', ['-C', repository, ...args])
  const { id: project } = await call('POST', 'projects', { name: 'Pantry', working_dir: repository })
  return { call, project }
}
