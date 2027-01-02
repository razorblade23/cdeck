// Every place that words a Task's number, with Tasks whose id is not their number. The Project is a
// recipe book; in each case another Task, "Decoy", has as its id the number of the Task named.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { deskRows } from '../desk/deskView.ts'
import { draftSummaryView } from '../projects/projectDraft.ts'
import { runsQuestion } from './queuedRuns.ts'
import { buildsOn, leftOutLine as childLeftOut } from '../workflows/runChildren.ts'
import { failureLine, leftOutLine as nextLeftOut } from '../workflows/runNext.ts'
import { cancelledNote, oldBranchWarning, queuedShort } from '../workflows/runSummary.ts'
import { combineLine } from '../workflows/stepLines.ts'
import { blockedByNumbers, blockedLine } from './blockers.ts'
import { mapGroups, mapItem, mapTasks, nextStep, tasksByNumber, type MapTask } from './blockedMap.ts'
import { claimLine } from './claims.ts'
import { parentSummary } from './panelParts.ts'
import { underParent } from './parentCard.ts'

// The Task meant has id 301 and number 7. The Decoy has id 7 and number 90.
const flour = { id: 301, number: 7, title: 'Weigh the flour', column: 'later' as const, wontfix: false, in_intake: false }

function task(id: number, number: number, title: string, extra: Partial<MapTask & { ancestors: { id: number; number: number; title: string; column: 'later' }[] }> = {}) {
  return {
    id,
    number,
    project_id: 1,
    title,
    column: 'later',
    parent_id: null,
    parent_number: null,
    labels: [],
    blocked: false,
    blocked_by: [],
    blocked_child_ids: [],
    children: [],
    ancestors: [],
    child_progress: null,
    claim: null,
    has_session: false,
    session_state: null,
    ...extra,
  } satisfies MapTask & { ancestors: unknown[] }
}

const IDLE = { run: undefined, needsYouRun: undefined, needsYouSession: undefined, toReview: undefined }

test('a blocker, a parent and a Claim holder are named by number', () => {
  assert.equal(blockedByNumbers({ blocked_by: [flour] }), 'Blocked by T-7')
  assert.equal(
    blockedLine({ blocked: true, blocked_by: [flour], freed_by_wontfix: [] }),
    'Blocked by T-7 Weigh the flour',
  )
  const parent = { parent_id: 301, parent_number: 7, parent_title: flour.title }
  assert.equal(parentSummary(parent), 'T-7 Weigh the flour')
  assert.deepEqual(underParent(parent), { id: 301, number: 'T-7', title: flour.title })
  assert.equal(
    claimLine({ claim: { holder_task_id: 301, holder_task_number: 7, holder_title: flour.title } }),
    'Claimed by the Session on T-7 Weigh the flour',
  )
})

test('the Blocked map words numbers, orders by them and opens the Task each names', () => {
  const tasks = [
    task(7, 90, 'Decoy', { blocked: true, blocked_by: [{ ...flour, id: 302, number: 8, title: 'Eggs' }] }),
    task(302, 8, 'Eggs'),
    task(400, 2, 'Bake', {
      blocked: true,
      blocked_by: [flour],
      parent_id: 500,
      parent_number: 3,
      ancestors: [{ id: 500, number: 3, title: 'Cake', column: 'later' }],
    }),
    task(301, 7, flour.title),
  ]
  const board = { now: [], next: [], later: tasks, done: [] }
  const shown = mapTasks(board, 1)
  assert.deepEqual(shown.map((t) => t.number), [2, 7, 8, 90])
  assert.deepEqual(mapGroups(shown, new Set()).map((g) => g.first), [2, 8])

  const bake = tasks[2]
  const item = mapItem(bake, IDLE, { lines: [], heldUp: new Map() })
  assert.equal(item.blockedBy, 'Blocked by T-7')
  assert.ok(item.state.some((part) => part.text === 'Under T-3'))
  const inside = mapItem(
    task(400, 2, 'Bake', { children: [{ ...flour, latest_run_state: null }] }),
    IDLE,
    { lines: [{ from: 301, to: 400, kind: 'child' }], heldUp: new Map() },
  )
  assert.deepEqual(inside.lines, ['Waits for T-7 inside it'])
  const claimed = task(400, 2, 'Bake', {
    claim: { holder_task_id: 301, holder_task_number: 7, holder_title: flour.title },
  })
  assert.equal(nextStep(claimed, IDLE)?.text, 'Claimed by T-7.')

  const named = tasksByNumber(shown)
  assert.equal(named.get(7)?.id, 301)
  assert.equal(named.get(90)?.id, 7)
  assert.equal(named.get(3)?.id, 500)
})

test('Runs name the Tasks that hold, drop or lack them by number', () => {
  assert.equal(queuedShort('task_blocked', [{ ...flour, state: 'open' }]), 'waiting for T-7')
  assert.match(
    cancelledNote({
      state: 'cancelled',
      cancelled_by: 'blocker_dropped',
      dropped_blocker_id: 301,
      dropped_blocker_number: 7,
      dropped_blocker_title: flour.title,
    }) ?? '',
    /because T-7 Weigh the flour was dropped/,
  )
  assert.match(oldBranchWarning([flour]) ?? '', /before T-7 Weigh the flour was merged/)
  assert.match(
    runsQuestion([{ id: 4, task_id: 301, task_number: 7, task_title: flour.title, effect: 'start' }]),
    /Run 4 on T-7\b/,
  )
})

test('Run children, Run Next and Combine name Tasks by number', () => {
  const out = { task_id: 301, task_number: 7, title: flour.title, reason: 'done', message: 'It is in Done.' }
  assert.equal(childLeftOut(out), 'T-7 Weigh the flour: It is in Done.')
  assert.equal(nextLeftOut(out), 'T-7 Weigh the flour: It is in Done.')
  assert.equal(buildsOn({ blocked_by_numbers: [7] }), 'Builds on T-7')
  assert.match(failureLine({ runs: [], failed: out }) ?? '', /T-7 Weigh the flour could not begin/)
  assert.equal(combineLine({ task_number: 7, title: flour.title }), 'T-7 Weigh the flour')
})

test('the Desk gives each row the number, and opens by the id', () => {
  const [row] = deskRows([
    {
      kind: 'run',
      run_id: 1,
      task_id: 301,
      task_number: 7,
      task_title: flour.title,
      project_id: 1,
      project_name: 'Recipes',
      state: 'cancelled',
      parent_run_id: null,
      parent_title: null,
      parent_task_title: null,
      track: null,
      step_key: null,
      children: [
        { run_id: 2, task_id: 302, task_number: 8, task_title: 'Eggs', state: 'failed', step_key: null, queued_for: null },
      ],
      has_questions: false,
      dropped_blocker_id: 7,
      dropped_blocker_number: 90,
      dropped_blocker_title: 'Decoy',
    } as unknown as Parameters<typeof deskRows>[0][number],
  ])
  assert.deepEqual([row.taskId, row.taskNumber], [301, 7])
  assert.deepEqual([row.children[0].taskId, row.children[0].taskNumber], [302, 8])
  assert.ok(row.details.includes('Blocker T-90 Decoy dropped'))
})

test("the Project Draft's moves name Tasks by number", () => {
  const none = { added: [], removed: [], changed: [], moved: [] }
  const view = draftSummaryView(
    { kinds: [], areas: [], tracks: [] } as never,
    { kinds: [], areas: [], tracks: [] } as never,
    {
      kinds: none,
      areas: none,
      tracks: none,
      never_match: [],
      blocks_save: [],
      stale: false,
      starts_on: [],
      starts_off: [],
      merges_on: [],
      merges_off: [],
      priorities_changed: [],
      moves: [{ task_id: 301, task_number: 7, title: flour.title, from_track: 'a', to_track: 'b', from_workflow: null, to_workflow: null }],
    } as never,
  )
  assert.match(view.moves[0], /^T-7 Weigh the flour: /)
})
