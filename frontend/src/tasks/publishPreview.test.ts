import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../api/client.ts'
import { previewOutdated, publishWarnings, type PublishPreview } from './publishPreview.ts'

const preview = (changes: Partial<PublishPreview> = {}): PublishPreview => ({
  repo: 'octo/alpha',
  title: 'A title',
  body: 'A body',
  digest: 'd',
  mentions: [],
  task_references: [],
  existing_issue_number: null,
  ...changes,
})

test('a plain preview has nothing to point out', () => {
  assert.deepEqual(publishWarnings(preview()), [])
})

test('mentions and Task references are each pointed out', () => {
  const warnings = publishWarnings(
    preview({ mentions: ['@alice', '@octo/team'], task_references: ['T-42'] }),
  )
  assert.equal(warnings.length, 2)
  assert.match(warnings[0], /@alice, @octo\/team/)
  assert.match(warnings[1], /T-42/)
})

test('an Issue an earlier try made is pointed out', () => {
  const [warning] = publishWarnings(preview({ existing_issue_number: 7 }))
  assert.match(warning, /#7/)
})

test('only the refusal for an outdated preview means to read it again', () => {
  assert.equal(previewOutdated(new ApiError(409, 'm', 'preview_outdated')), true)
  assert.equal(previewOutdated(new ApiError(409, 'm', 'task_already_linked')), false)
  assert.equal(previewOutdated(new Error('x')), false)
})
