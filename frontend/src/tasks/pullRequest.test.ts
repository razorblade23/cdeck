import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  canMerge,
  canOpenDraft,
  canOpenPullRequest,
  notTestedLine,
  resolveOffer,
  checksLine,
  chosenMethod,
  localMergeLine,
  mergeButtonLabel,
  mergeMode,
  mergeOutcome,
  mergeRefusal,
  mergeRequest,
  mergingLine,
  needsLookingAgain,
  openingDraftLine,
  pullRequestOffer,
  pullRequestRequest,
  resolvingLine,
  splitFindings,
} from './pullRequest.ts'

const state = (changes: Record<string, unknown> = {}) => ({
  available: true,
  url: null,
  disabled_reason: null,
  warning: null,
  title: 'A title',
  body: '',
  ...changes,
})

test('nothing is offered before the state is known', () => {
  assert.deepEqual(pullRequestOffer(undefined), { kind: 'hidden' })
})

test('nothing is offered for a Project without a GitHub repo', () => {
  assert.deepEqual(pullRequestOffer(state({ available: false })), {
    kind: 'hidden',
  })
})

test('a Task that may not be given one gets the action disabled, with the reason', () => {
  const offer = pullRequestOffer(state({ disabled_reason: 'The Worktree of this Task is gone.' }))
  assert.deepEqual(offer, {
    kind: 'disabled',
    url: null,
    reason: 'The Worktree of this Task is gone.',
  })
})

test('an open Pull request keeps its link where the button is disabled', () => {
  const reason = 'This Task has an unfinished Run: wait for it to end.'
  const offer = pullRequestOffer(
    state({ url: 'https://github.com/o/a/pull/1', disabled_reason: reason }),
  )
  assert.deepEqual(offer, {
    kind: 'disabled',
    url: 'https://github.com/o/a/pull/1',
    reason,
  })
})

test('an eligible Task gets the action', () => {
  assert.deepEqual(pullRequestOffer(state()), { kind: 'open', url: null })
})

test('the dialog sends the title trimmed and the body as it is', () => {
  assert.deepEqual(pullRequestRequest('  Fix it \n', 'Closes #1\n'), {
    title: 'Fix it',
    body: 'Closes #1\n',
  })
})

test('the dialog does not confirm without a title', () => {
  assert.equal(canOpenPullRequest('   '), false)
  assert.equal(canOpenPullRequest('x'), true)
})

const assessment = (changes: Record<string, unknown> = {}) => ({
  available: true,
  title: 'A title',
  body: 'Closes #1',
  head: 'abc123',
  pull_request_url: null,
  pull_request_draft: null,
  merged_url: null,
  checks: null,
  checks_unread: false,
  methods: ['merge', 'squash', 'rebase'],
  default_method: 'merge',
  findings: [],
  refusal: null,
  local: false,
  target_branch: null,
  pushes: false,
  remote_host: null,
  resolve: null,
  resolution_tested: null,
  readiness: null,
  ...changes,
})

const finding = (code: string, refuses: boolean) => ({
  code,
  message: `words of ${code}`,
  refuses,
})

test('findings that refuse are told apart from warnings', () => {
  const found = assessment({
    findings: [
      finding('conflict', true),
      finding('github_changes', false),
      finding('checks_failed', false),
    ],
  })
  assert.deepEqual(splitFindings(found), {
    refusals: ['words of conflict'],
    warnings: ['words of github_changes', 'words of checks_failed'],
  })
})

test('an unfinished Parent Run is a warning that leaves Merge to be pressed', () => {
  const message =
    "The Parent Run on T-12 The parent is not finished yet: merging now brings this Child Task's work into the default branch before the Parent Task's."
  const parent = { code: 'parent_run_unfinished', message, refuses: false }
  for (const found of [
    assessment({ findings: [parent] }),
    assessment({ findings: [parent], pull_request_url: 'u' }),
    assessment({ findings: [parent], local: true, target_branch: 'main', methods: [] }),
  ]) {
    assert.deepEqual(splitFindings(found), { refusals: [], warnings: [message] })
    assert.equal(canMerge(found, 'A title'), true)
    assert.equal(mergeRefusal(found), null)
  }
})

test('the checks are in words for each state, with and without a Pull request', () => {
  const url = 'https://github.com/o/a/pull/1'
  assert.match(checksLine(assessment()), /no Pull request/)
  assert.match(checksLine(assessment({ pull_request_url: url, checks: 'none' })), /none/)
  assert.match(checksLine(assessment({ pull_request_url: url, checks: 'running' })), /running/)
  assert.match(checksLine(assessment({ pull_request_url: url, checks: 'passed' })), /passed/)
  assert.match(checksLine(assessment({ pull_request_url: url, checks: 'failed' })), /failed/)
  assert.match(
    checksLine(assessment({ pull_request_url: url, checks_unread: true })),
    /could not be asked/,
  )
})

test('the dialog is for a new Pull request, an open one, a merged one, or refused', () => {
  assert.equal(mergeMode(assessment()), 'merge-new')
  assert.equal(mergeMode(assessment({ pull_request_url: 'u' })), 'merge-open')
  assert.equal(mergeMode(assessment({ merged_url: 'u' })), 'finish')
  assert.equal(mergeMode(assessment({ refusal: 'Conflicts.' })), 'refused')
  assert.equal(mergeMode(assessment({ head: null })), 'refused')
})

test('an already merged Pull request is finished, never refused', () => {
  const found = assessment({ merged_url: 'u', refusal: 'Conflicts.' })
  assert.equal(mergeMode(found), 'finish')
  assert.equal(mergeRefusal(found), null)
  assert.equal(mergeButtonLabel('finish', false), 'Finish Task')
  assert.equal(mergeButtonLabel('merge-new', true), 'Merging…')
  assert.equal(mergeButtonLabel('merge-local', false, true), 'Merge anyway')
  assert.equal(mergeButtonLabel('finish', false, true), 'Finish Task')
})

test('the refusal is told, with its words', () => {
  assert.equal(
    mergeRefusal(assessment({ refusal: 'Resolve it in a Session.' })),
    'Resolve it in a Session.',
  )
  assert.equal(mergeRefusal(assessment()), null)
})

test('Merge needs a title only where a Pull request is opened by it', () => {
  assert.equal(canMerge(assessment(), '  '), false)
  assert.equal(canMerge(assessment(), 'x'), true)
  assert.equal(canMerge(assessment({ pull_request_url: 'u' }), ''), true)
  assert.equal(canMerge(assessment({ refusal: 'no' }), 'x'), false)
})

test('a draft is opened only where no Pull request is open or merged and the branch is available', () => {
  assert.equal(canOpenDraft(assessment(), 'x'), true)
  assert.equal(canOpenDraft(assessment(), ' '), false)
  assert.equal(canOpenDraft(assessment({ pull_request_url: 'u' }), 'x'), false)
  assert.equal(canOpenDraft(assessment({ merged_url: 'u' }), 'x'), false)
  const gone = assessment({ findings: [finding('unavailable', true)] })
  assert.equal(canOpenDraft(gone, 'x'), false)
  // A conflict refuses Merge, not a draft.
  assert.equal(canOpenDraft(assessment({ findings: [finding('conflict', true)] }), 'x'), true)
})

test('the method is the one chosen if allowed, else the default', () => {
  const found = assessment({
    methods: ['squash', 'rebase'],
    default_method: 'squash',
  })
  assert.equal(chosenMethod(found, null), 'squash')
  assert.equal(chosenMethod(found, 'rebase'), 'rebase')
  assert.equal(chosenMethod(found, 'merge'), 'squash')
})

test('a press sends the head the dialog was shown and the method', () => {
  const sent = mergeRequest(assessment(), ' A title ', 'Body', 'squash')
  assert.deepEqual(sent, {
    title: 'A title',
    body: 'Body',
    method: 'squash',
    expected_head: 'abc123',
  })
})

test('a press on an open Pull request sends no title or body', () => {
  const sent = mergeRequest(assessment({ pull_request_url: 'u' }), 'T', 'B', null)
  assert.deepEqual(sent, {
    title: '',
    body: '',
    method: 'merge',
    expected_head: 'abc123',
  })
})

test('what a refusal says is stale makes the dialog look again', () => {
  assert.equal(needsLookingAgain('branch_moved'), true)
  assert.equal(needsLookingAgain('conflict'), true)
  assert.equal(needsLookingAgain('merge_refused'), false)
  assert.equal(needsLookingAgain(undefined), false)
})

test('a merge that did not finish the Task says why', () => {
  const base = { url: 'u', head: 'h', method: 'merge', merge_commit: null, pushed: false }
  const done = mergeOutcome({ ...base, finished: true, note: null })
  assert.equal(done.done, true)
  const left = mergeOutcome({
    ...base,
    finished: false,
    note: 'The next Sync will finish the Task.',
  })
  assert.equal(left.done, false)
  assert.equal(left.lines.at(-1), 'The next Sync will finish the Task.')
})

test('a press under way says what it does, by what the dialog merges', () => {
  assert.equal(
    mergingLine('merge-new', false, 0),
    'Pushing the branch, opening the Pull request and merging it on GitHub…',
  )
  assert.equal(mergingLine('merge-open', false, 3), 'Merging the Pull request on GitHub…')
  assert.equal(
    mergingLine('merge-open', true, 3),
    'Marking the draft ready and merging it on GitHub…',
  )
  assert.equal(mergingLine('finish', false, 9), 'Finishing the Task…')
  assert.equal(openingDraftLine(0), 'Pushing the branch and opening a draft on GitHub…')
})

test('a wait of 10 seconds or more says how long it has taken', () => {
  assert.equal(mergingLine('merge-open', false, 9), 'Merging the Pull request on GitHub…')
  assert.equal(mergingLine('merge-open', false, 10), 'Merging the Pull request on GitHub… · 10 s')
  assert.equal(
    mergingLine('merge-open', true, 14),
    'Marking the draft ready and merging it on GitHub… · 14 s',
  )
  assert.equal(
    mergingLine('merge-new', false, 31),
    'Pushing the branch, opening the Pull request and merging it on GitHub… · 31 s',
  )
  assert.equal(mergingLine('finish', false, 12), 'Finishing the Task… · 12 s')
  assert.equal(openingDraftLine(14), 'Pushing the branch and opening a draft on GitHub… · 14 s')
  assert.equal(resolvingLine(0), 'Looking at the branch and starting the Run…')
  assert.equal(resolvingLine(11), 'Looking at the branch and starting the Run… · 11 s')
})

const local = (changes: Record<string, unknown> = {}) =>
  assessment({
    local: true,
    target_branch: 'main',
    methods: [],
    title: 'A title',
    ...changes,
  })

test('a Project with no GitHub repo merges with git, with no method, title or draft', () => {
  const found = local()
  assert.equal(mergeMode(found), 'merge-local')
  assert.equal(canMerge(found, ''), true)
  assert.equal(canOpenDraft(found, 'A title'), false)
  assert.deepEqual(mergeRequest(found, 'A title', 'body', 'squash'), {
    title: '',
    body: '',
    expected_head: 'abc123',
  })
})

test('a local merge that is refused cannot be pressed, and says why', () => {
  const found = local({ refusal: 'The main checkout is on no branch.' })
  assert.equal(mergeMode(found), 'refused')
  assert.equal(canMerge(found, ''), false)
  assert.equal(mergeRefusal(found), 'The main checkout is on no branch.')
})

test('the dialog says which branch a local merge goes into, and where it is pushed', () => {
  assert.match(localMergeLine(local()), /into main in the main checkout/)
  assert.doesNotMatch(localMergeLine(local()), /origin/)
  const pushed = localMergeLine(
    local({ target_branch: 'trunk', pushes: true, remote_host: 'git.example.org' }),
  )
  assert.match(pushed, /into trunk on origin \(git\.example\.org\)/)
  assert.match(pushed, /not pushed/)
})

test('the line while a local merge is under way names the branch', () => {
  assert.equal(
    mergingLine('merge-local', false, 0, { target: 'main', pushes: false }),
    'Merging into main…',
  )
  assert.equal(
    mergingLine('merge-local', false, 0, { target: 'trunk', pushes: true }),
    'Pushing trunk to origin…',
  )
})

test('a local merge says where the branch went, not that a Pull request was merged', () => {
  const made = { url: null, head: 'abc', method: 'merge', merge_commit: 'def', note: null }
  assert.deepEqual(
    mergeOutcome({ ...made, finished: true, target_branch: 'main', pushed: false }),
    { done: true, lines: ['The branch is merged into main.', 'The Task is done.'] },
  )
  assert.equal(
    mergeOutcome({ ...made, finished: true, target_branch: 'trunk', pushed: true }).lines[0],
    'The branch is merged into trunk and pushed to origin.',
  )
})

test('a Conflict is offered to an Agent, or says why not', () => {
  assert.equal(resolveOffer(assessment()), null)
  assert.deepEqual(
    resolveOffer(assessment({ resolve: { offered: true, reason: null, message: null } })),
    { offered: true },
  )
  assert.deepEqual(
    resolveOffer(
      assessment({ resolve: { offered: false, reason: 'live_session', message: 'A Session is live.' } }),
    ),
    { offered: false, why: 'A Session is live.' },
  )
})

test('Not tested is said only of a Resolution that nothing tested', () => {
  assert.equal(notTestedLine(assessment()), null)
  assert.equal(notTestedLine(assessment({ resolution_tested: true })), null)
  assert.match(notTestedLine(assessment({ resolution_tested: false })) ?? '', /^Not tested/)
  // It does not keep you from merging.
  assert.equal(canMerge(assessment({ resolution_tested: false }), 'A title'), true)
})
