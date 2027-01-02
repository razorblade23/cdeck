import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  discardQuestion,
  isStale,
  draftSummaryView,
  listsChanged,
  openedLists,
  openQuestion,
  projectIdOfDraftHash,
  readDraftAndSummary,
  savedOutcome,
  saveOpened,
  type ProjectDraft,
  type ProjectDraftSummary,
} from './projectDraft.ts'
import { tracksBody } from './tracksEditor.ts'

const track = (name: string, workflow: string, efforts: string[] | null = null) => ({
  name,
  workflow,
  kinds: null,
  efforts,
  areas: null,
  start_when_taken_on: false,
  merge_without_you: false,
})

const SAVED = {
  kinds: [{ name: 'human', description: 'Yours', built_in: true }],
  areas: [{ name: 'ui', description: 'Screens' }],
  tracks: [track('human', 'human'), track('small', 'flow', ['small']), track('default', 'human')],
}

const DRAFT: ProjectDraft = {
  project_id: 1,
  kinds: [...SAVED.kinds, { name: 'docs', description: '', built_in: false }],
  areas: [{ name: 'ui', description: 'What you see' }],
  tracks: [track('human', 'human'), track('small', '', ['small', 'large']), track('default', 'human')],
  version: 'v',
  task_id: 12, task_number: 12,
  reason: 'why',
  created_at: '2026-01-01T00:00:00Z',
}

const NONE = { added: [], removed: [], changed: [], moved: [] }
const SUMMARY: ProjectDraftSummary = {
  kinds: NONE,
  areas: NONE,
  tracks: NONE,
  blocks_save: [],
  never_match: [],
  moves: [],
  stale: false,
  starts_on: [],
  starts_off: [],
  merges_on: [],
  merges_off: [],
  priorities_changed: [],
}

test('only the lists and the lines with something to say are shown', () => {
  const view = draftSummaryView(SAVED, DRAFT, {
    ...SUMMARY,
    kinds: { ...NONE, added: ['docs'] },
    tracks: { ...NONE, removed: ['old'], moved: ['small'] },
  })
  assert.deepEqual(view.lists, [
    { list: 'Kinds', lines: [{ label: 'Added', items: ['docs'] }], changed: [] },
    {
      list: 'Tracks',
      lines: [
        { label: 'Removed', items: ['old'] },
        { label: 'Moved', items: ['small'] },
      ],
      changed: [],
    },
  ])
  assert.equal(view.empty, false)
})

test('a changed Area gives its description before and after, a changed Track its rule', () => {
  const view = draftSummaryView(SAVED, DRAFT, {
    ...SUMMARY,
    areas: { ...NONE, changed: ['ui'] },
    tracks: { ...NONE, changed: ['small'] },
  })
  assert.deepEqual(view.lists, [
    {
      list: 'Areas',
      lines: [],
      changed: [{ name: 'ui', before: 'Screens', after: 'What you see' }],
    },
    {
      list: 'Tracks',
      lines: [],
      changed: [
        {
          name: 'small',
          before: 'Effort small → flow',
          after: 'Effort small or large → none picked',
        },
      ],
    },
  ])
})

test('an empty description is said', () => {
  const view = draftSummaryView(SAVED, { ...DRAFT, areas: [{ name: 'ui', description: '' }] }, {
    ...SUMMARY,
    areas: { ...NONE, changed: ['ui'] },
  })
  assert.equal(view.lists[0].changed[0].after, 'no description')
})

test('moves, what blocks the save and never-match lines are put in words', () => {
  const view = draftSummaryView(SAVED, DRAFT, {
    ...SUMMARY,
    blocks_save: ['No such Workflow.'],
    never_match: [{ place: 2, caught_by: 1 }],
    moves: [
      {
        task_id: 12, task_number: 12,
        title: 'Fix it',
        from_track: 'small',
        from_workflow: 'small',
        to_track: 'gated',
        to_workflow: '',
      },
      {
        task_id: 13, task_number: 13,
        title: 'Word it',
        from_track: 'small',
        from_workflow: 'flow',
        to_track: 'gated',
        to_workflow: 'flow',
      },
    ],
    stale: true,
  })
  assert.deepEqual(view.moves, [
    'T-12 Fix it: small → gated, Workflow small → none picked',
    'T-13 Word it: small → gated, Workflow flow (unchanged)',
  ])
  assert.equal(view.movesHeading, 'Moves 2 waiting Tasks')
  assert.deepEqual(view.blocks, ['No such Workflow.'])
  assert.deepEqual(view.neverMatch, [
    'The default Track can never match: the small Track above it matches all it would.',
  ])
  assert.equal(view.stale, true)
  assert.equal(view.empty, true)
})

test('opening asks only where stale or where it replaces unsaved lists, once for both', () => {
  assert.equal(openQuestion('mine', { stale: false, replaces: false }), null)
  assert.match(openQuestion('mine', { stale: true, replaces: false })!, /have changed since/)
  assert.match(openQuestion('mine', { stale: false, replaces: true })!, /unsaved changes/)
  const both = openQuestion('mine', { stale: true, replaces: true })!
  assert.match(both, /have changed since/)
  assert.match(both, /unsaved changes/)
  assert.match(both, /Open it anyway\?$/)
})

test('discarding asks by the Project and says what is lost and kept', () => {
  assert.equal(
    discardQuestion('mine', false),
    'Discard the Draft of the Kinds, Areas and Tracks of "mine"? The Draft can\'t be brought back. The Project is left as it is.',
  )
  assert.match(discardQuestion('mine', true), /go back to the saved ones/)
})

test('a Draft is stale by its version even where its summary could not be read', () => {
  const read = { draft: { ...DRAFT, version: 'old' }, summary: null, summaryFailure: 'down' }
  assert.equal(isStale(read, { lists_version: 'new' }), true)
  assert.equal(isStale(read, { lists_version: 'old' }), false)
})

test('the opened lists take keys no row has, and count as changed', () => {
  const current = openedLists({ ...DRAFT, ...SAVED }, { kinds: [], areas: [], rules: [] })
  assert.equal(listsChanged(current, SAVED), false)
  const opened = openedLists(DRAFT, current)
  assert.equal(listsChanged(opened, SAVED), true)
  for (const list of ['kinds', 'areas', 'rules'] as const) {
    const keys = opened[list].map((row) => row.key)
    assert.equal(new Set(keys).size, keys.length)
    assert.ok(keys.every((key) => !current[list].some((row) => row.key === key)))
  }
  assert.equal(opened.kinds[0].builtIn, true)
})

const failing = (reason: string, message = 'Nope.') => async () => {
  throw Object.assign(new Error(message), { reason })
}
const saved = async () => ({ tracks_never_match: [] as unknown[] })

test('a save discards the opened Draft and closes', async () => {
  const outcome = await saveOpened(saved, async () => {})
  assert.deepEqual(savedOutcome(outcome), [])
})

test('a Draft already gone is no error', async () => {
  const outcome = await saveOpened(saved, failing('no_project_draft'))
  assert.deepEqual(savedOutcome(outcome), [])
})

test('a newer Draft, or a failed discard, is said', async () => {
  assert.deepEqual(savedOutcome(await saveOpened(saved, failing('draft_replaced'))), [
    'Saved. A newer Draft arrived meanwhile; it is still waiting.',
  ])
  assert.deepEqual(savedOutcome(await saveOpened(saved, failing('other', 'No network.'))), [
    'Saved, but the Draft could not be discarded: No network.',
  ])
})

test('neither the never-match notice nor the Draft one is lost', async () => {
  const outcome = await saveOpened(
    async () => ({ tracks_never_match: [{}] }),
    failing('draft_replaced'),
  )
  assert.equal(savedOutcome(outcome).length, 2)
})

test('a save with no opened Draft discards nothing', async () => {
  const outcome = await saveOpened(saved, null)
  assert.deepEqual(savedOutcome(outcome), [])
})

test('a refused save discards nothing', async () => {
  let discarded = false
  await assert.rejects(
    saveOpened(failing('track_workflow'), async () => {
      discarded = true
    }),
  )
  assert.equal(discarded, false)
})

test('the summary read is the one of the Draft given with it', async () => {
  const newer = { ...DRAFT, created_at: '2026-01-02T00:00:00Z' }
  const drafts = [DRAFT, newer, newer, newer]
  const read = await readDraftAndSummary(
    async () => drafts.shift()!,
    async () => SUMMARY,
  )
  assert.equal(read!.draft.created_at, newer.created_at)
})

test('a Draft that is gone reads as none, and a failed summary leaves the Draft', async () => {
  assert.equal(await readDraftAndSummary(failing('no_project_draft'), async () => SUMMARY), null)
  const read = await readDraftAndSummary(async () => DRAFT, failing('other', 'Broken.'))
  assert.equal(read!.summary, null)
  assert.equal(read!.summaryFailure, 'Broken.')
})

test('the address of a tapped Notification names the Project', () => {
  assert.equal(projectIdOfDraftHash('#project-draft-7'), 7)
  for (const hash of ['', '#time-limit', '#project-draft-', '#project-draft-0', '#project-draft-x']) {
    assert.equal(projectIdOfDraftHash(hash), null)
  }
})

test('says which Tracks it switches on and off, and what each becomes', () => {
  const on = { ...track('small', 'flow', ['small']), start_when_taken_on: true }
  const view = draftSummaryView(
    SAVED,
    { ...DRAFT, tracks: [track('human', 'human'), on, track('default', 'human')] },
    {
      ...SUMMARY,
      tracks: { ...NONE, added: ['maps'], changed: ['small'] },
      starts_on: ['small', 'maps'],
      starts_off: ['default'],
    },
  )
  assert.deepEqual(view.lists, [
    {
      list: 'Tracks',
      lines: [
        { label: 'Added', items: ['maps'] },
        { label: 'Start when taken on, turned on', items: ['small', 'maps'] },
        { label: 'Start when taken on, turned off', items: ['default'] },
      ],
      changed: [
        {
          name: 'small',
          before: 'Effort small → flow',
          after: 'Effort small → flow, starts when taken on',
        },
      ],
    },
  ])
})

test('says which Tracks it would let merge without you, and no longer', () => {
  const on = { ...track('small', 'flow', ['small']), merge_without_you: true }
  const view = draftSummaryView(
    SAVED,
    { ...DRAFT, tracks: [track('human', 'human'), on, track('default', 'human')] },
    {
      ...SUMMARY,
      tracks: { ...NONE, changed: ['small'] },
      merges_on: ['small'],
      merges_off: ['default'],
    },
  )
  const [tracks] = view.lists
  assert.deepEqual(tracks.lines, [
    { label: 'May merge without you, turned on', items: ['small'] },
    { label: 'May merge without you, turned off', items: ['default'] },
  ])
  assert.equal(tracks.changed[0].after, 'Effort small → flow, may merge without you')
})

test('a changed Priority is shown as a word, and a save sends it', () => {
  const draft: ProjectDraft = {
    ...DRAFT,
    tracks: [
      track('human', 'human'),
      { ...track('small', 'flow', ['small']), priority: 'urgent' },
      { ...track('maps', 'flow'), priority: 'low' },
      { ...track('default', 'human'), priority: 'normal' },
    ],
  }
  const saved = { ...SAVED, tracks: [...SAVED.tracks.slice(0, 2), { ...track('default', 'human'), priority: 'high' as const }] }
  const view = draftSummaryView(saved, draft, {
    ...SUMMARY,
    tracks: { ...NONE, added: ['maps'], changed: ['small', 'default'] },
    priorities_changed: ['small', 'maps', 'default'],
  })
  const [tracks] = view.lists
  assert.deepEqual(tracks.lines.at(-1), {
    label: 'Priority changed',
    items: ['small: Normal → Urgent', 'maps: Normal → Low', 'default: High → Normal'],
  })
  assert.deepEqual(
    tracks.changed.map((one) => [one.before, one.after]),
    [
      ['Effort small → flow', 'Effort small → flow, Priority Urgent'],
      ['everything else → human, Priority High', 'everything else → human'],
    ],
  )
  const opened = openedLists(draft, openedLists(saved, { kinds: [], areas: [], rules: [] }))
  assert.equal(listsChanged(opened, saved), true)
  assert.deepEqual(
    tracksBody(opened.rules).map((rule) => rule.priority),
    [null, 'urgent', 'low', 'normal'],
  )
})
