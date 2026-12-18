import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  atCancelledJoin,
  childrenToSend,
  isIssueChanged,
  parentRetryView,
} from './parentRetry.ts'
import { ApiError } from '../api/client.ts'
import { failureDock } from './runView.ts'

const text = (title: string) => ({ title, body: `${title} body`, comments: [], notes: [] })
const returning = (id: number) => ({
  run_id: id * 10,
  task_id: id,
  title: `Child ${id}`,
  text: text(`Child ${id}`),
})

test('the form lists returning children, those that stay Cancelled with why, and sends each text', () => {
  const view = parentRetryView({
    offered: true,
    returning: [returning(1), returning(2)],
    excluded: [
      {
        run_id: 30,
        task_id: 3,
        title: 'Child 3',
        reason: { code: 'blocker_stays', message: 'builds on Child 4, which stays Cancelled' },
      },
    ],
  } as never)
  assert.ok(view)
  assert.deepEqual(view.returning.map((c) => c.title), ['Child 1', 'Child 2'])
  assert.equal(view.excluded[0].reason, 'builds on Child 4, which stays Cancelled')
  assert.equal(view.warning, null)
  assert.deepEqual(childrenToSend(view), { '1': text('Child 1'), '2': text('Child 2') })
})

test('no returning child shows a warning, and the Retry is still offered', () => {
  const view = parentRetryView({ offered: true, returning: [], excluded: [] } as never)
  assert.match(view!.warning ?? '', /No Child Run comes back/)
  assert.deepEqual(childrenToSend(view!), {})
})

test('no Parent Retry on offer gives no form, and the Join Parent keeps no Retry button', () => {
  assert.equal(parentRetryView({ offered: false, returning: [], excluded: [] } as never), null)
  assert.equal(parentRetryView(undefined), null)
  const run = {
    state: 'cancelled',
    cancelled_by: 'user',
    parent: null,
    children: [{}],
    superseded: false,
    steps: [{ key: 'join', type: 'join', state: 'cancelled', attempts: [] }],
  }
  assert.equal(atCancelledJoin(run), true)
  assert.equal(failureDock(run as never), null)
  assert.equal(failureDock(run as never, true)?.stepKey, 'join')
})

test('issue_changed is told apart from other refusals', () => {
  assert.equal(isIssueChanged(new ApiError(409, 'x', 'issue_changed')), true)
  assert.equal(isIssueChanged(new ApiError(409, 'x', 'other')), false)
  assert.equal(isIssueChanged(null), false)
})
