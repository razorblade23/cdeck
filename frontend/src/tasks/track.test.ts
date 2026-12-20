import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  assessmentDraft,
  assessmentRequest,
  assessmentText,
  assessmentWhy,
  cardAssessment,
  matchedRuleText,
  overrideRefusal,
  toggleArea,
  trackLabel,
  trackSourceText,
} from './track.ts'

test('a Task without a Track is shown as untriaged', () => {
  assert.equal(trackLabel({ track: null }), 'untriaged')
})

test('a Task with a Track shows its name', () => {
  assert.equal(trackLabel({ track: 'small' }), 'small')
})

test('a Task’s Assessment is shown as Kind · Effort · Areas, and nothing while untriaged', () => {
  assert.equal(assessmentText({ kind: null, effort: null, areas: [] }), null)
  assert.equal(assessmentText({ kind: 'technical', effort: 'small', areas: [] }), 'technical · small')
  assert.equal(
    assessmentText({ kind: 'design', effort: 'trivial', areas: ['ui', 'auth'] }),
    'design · trivial · ui, auth',
  )
})

test('nothing is said of where an untriaged Task came from', () => {
  assert.equal(
    trackSourceText({
      track: null,
      assessment_source: null,
      assessment_reason: null,
      assessment_run_id: null,
      track_awaits_dispatch: false,
    }),
    null,
  )
})

test('a Track you set says so, with your reason when there is one', () => {
  const base = {
    track: 'large',
    assessment_source: 'you',
    assessment_run_id: null,
    track_awaits_dispatch: false,
  } as const
  assert.equal(
    trackSourceText({ ...base, assessment_reason: 'Touches the schema' }),
    'Set by you: Touches the schema',
  )
  assert.equal(trackSourceText({ ...base, assessment_reason: null }), 'Set by you')
})

test('a Track a Run set names the source, the Run and its reason', () => {
  const base = { track: 'small', assessment_run_id: 7, track_awaits_dispatch: false } as const
  assert.equal(
    trackSourceText({ ...base, assessment_source: 'triage', assessment_reason: 'One file' }),
    'Set by triage in Run #7: One file',
  )
  assert.equal(
    trackSourceText({ ...base, assessment_source: 'escalation', assessment_reason: null }),
    'Set by escalation in Run #7',
  )
})

test('the Assessment can be changed only while the Task has no unfinished Run, and says why not', () => {
  assert.equal(overrideRefusal({ has_unfinished_run: false }), null)
  assert.match(overrideRefusal({ has_unfinished_run: true }) ?? '', /unfinished Run/)
})

test('the rule that matched is named by its place, counted from 1, and its name', () => {
  assert.equal(matchedRuleText('small', 0), 'rule 1, small')
  assert.equal(matchedRuleText('ui-trivial', 4), 'rule 5, ui-trivial')
  assert.equal(matchedRuleText('small', null), null)
  assert.equal(matchedRuleText(null, 2), null)
})

test('a Card shows the Assessment and the Track it leads to, and nothing while untriaged', () => {
  assert.deepEqual(
    cardAssessment({ kind: 'technical', effort: 'small', areas: ['ui'], track: 'small', track_place: 2 }),
    { assessment: 'technical · small · ui', track: 'small', rule: 'rule 3, small' },
  )
  assert.equal(
    cardAssessment({ kind: null, effort: null, areas: [], track: null, track_place: null }),
    null,
  )
})

test('why an Assessment is as it is: Triage, the Escalate, or you', () => {
  assert.equal(assessmentWhy(null, 'x'), null)
  assert.equal(assessmentWhy('triage', 'One file'), 'Triage: One file')
  assert.equal(assessmentWhy('escalation', null), 'Escalate')
  assert.equal(assessmentWhy('you', null), 'You changed the Assessment')
  assert.equal(assessmentWhy('you', 'my call'), 'You changed the Assessment: my call')
})

test('the form starts from the Assessment, or from technical and small for an untriaged Task', () => {
  assert.deepEqual(assessmentDraft({ kind: 'design', effort: 'large', areas: ['ui'] }), {
    kind: 'design',
    effort: 'large',
    areas: ['ui'],
    reason: '',
  })
  assert.deepEqual(assessmentDraft({ kind: null, effort: null, areas: [] }), {
    kind: 'technical',
    effort: 'small',
    areas: [],
    reason: '',
  })
})

test('an Area is ticked or unticked, and the list keeps the order of the Project’s Areas', () => {
  const choices = ['ui', 'auth', 'docs']
  assert.deepEqual(toggleArea(['docs'], choices, 'ui'), ['ui', 'docs'])
  assert.deepEqual(toggleArea(['ui', 'docs'], choices, 'ui'), ['docs'])
})

test('the form sends the reason trimmed, or null, and only Areas the Project still has', () => {
  const draft = { kind: 'technical', effort: 'small', areas: ['ui', 'gone'], reason: '  ' }
  assert.deepEqual(assessmentRequest(draft, ['ui', 'auth']), {
    kind: 'technical',
    effort: 'small',
    areas: ['ui'],
    reason: null,
  })
  assert.equal(assessmentRequest({ ...draft, reason: ' my call ' }, ['ui']).reason, 'my call')
})

test('a Track a local Backend chose says it waits for your Dispatch', () => {
  assert.equal(
    trackSourceText({
      track: 'small',
      assessment_source: 'triage',
      assessment_reason: 'One file',
      assessment_run_id: 7,
      track_awaits_dispatch: true,
    }),
    'Set by triage in Run #7: One file. Chosen by a local Backend, so it is waiting for your Dispatch (▷ Run)',
  )
})
