import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { Project } from './api'
import { formContents, isUnsaved, savedContents } from './formContents.ts'
import { draftsFromKinds } from './kinds.ts'

const PROJECT = {
  id: 1,
  name: 'Mine',
  working_dir: '/home/me/mine',
  github_repo: null,
  colour: null,
  parallel_sessions: false,
  merge_method: 'merge',
  merge_without_you: false,
  wait_for_checks: true,
  triage_workflow: null,
  kinds: [{ name: 'human', description: 'Yours', built_in: true }],
  areas: [{ name: 'ui', description: 'Screens' }],
  tracks: [{ name: 'default', workflow: 'human', kinds: null, efforts: null, areas: null }],
} as unknown as Project

const opened = savedContents(PROJECT)

test('a form as it was opened has nothing unsaved, for a new Project too', () => {
  assert.equal(isUnsaved(opened, opened, PROJECT), false)
  const empty = savedContents(undefined)
  assert.equal(isUnsaved(empty, empty, undefined), false)
})

test('each setting that was changed is unsaved', () => {
  const changes: Partial<typeof opened>[] = [
    { name: 'Other' },
    { workingDir: '/elsewhere' },
    { githubRepo: 'me/mine' },
    { colour: '#123456' },
    { parallelSessions: true },
    { mergeMethod: 'squash' },
    { mergeWithoutYou: true },
    { waitForChecks: false },
    { triageWorkflow: 'triage' },
    { kinds: [] },
    { areas: [] },
    { tracks: [] },
  ]
  assert.equal(changes.length, Object.keys(opened).length)
  for (const change of changes) {
    assert.equal(isUnsaved({ ...opened, ...change }, opened, PROJECT), true, JSON.stringify(change))
  }
})

test('anything typed for a new Project is unsaved', () => {
  const empty = savedContents(undefined)
  assert.equal(isUnsaved({ ...empty, workingDir: '/' }, empty, undefined), true)
})

test('rows with new keys but the same entries are no change', () => {
  const kinds = draftsFromKinds(PROJECT.kinds ?? []).map((row) => ({ ...row, key: row.key + 9 }))
  const now = formContents({ ...opened, kinds, areas: [], rules: [] })
  assert.deepEqual(now.kinds, opened.kinds)
})

test('a change of the Project elsewhere leaves an untouched form with nothing unsaved', () => {
  const elsewhere = { ...PROJECT, name: 'Renamed', areas: [] }
  assert.equal(isUnsaved(opened, opened, elsewhere), false)
  // And what was then taken over from the Project, as when an opened Draft is discarded.
  assert.equal(isUnsaved({ ...opened, areas: [] }, opened, elsewhere), false)
  assert.equal(isUnsaved({ ...opened, mergeMethod: 'squash' }, opened, elsewhere), true)
})

test('a form just saved has nothing unsaved, though the server tidied it', () => {
  const sent = { ...opened, name: 'Mine too ' }
  const saved = { ...PROJECT, name: 'Mine too' }
  assert.equal(isUnsaved(sent, sent, saved), false)
  assert.equal(isUnsaved({ ...sent, name: 'Mine' }, sent, saved), true)
})
