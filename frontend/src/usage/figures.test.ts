import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  resetText,
  usageFigures,
  usageModel,
  type SessionUsage,
} from './figures.ts'

const NOW = Date.parse('2026-01-10T12:00:00Z')
const at = (hours: number) => new Date(NOW + hours * 3_600_000).toISOString()

const limit = (percentage: number, reportedHoursAgo = 1, resetsInHours = 1) => ({
  used_percentage: percentage,
  reported_at: at(-reportedHoursAgo),
  resets_at: at(resetsInHours),
})

function session(
  taskId: number,
  usage: Partial<SessionUsage['usage']> | null,
  agent = 'claude-code',
): SessionUsage {
  return {
    task_id: taskId,
    agent,
    usage: usage && {
      context_percentage: null,
      five_hour: null,
      seven_day: null,
      ...usage,
    },
  }
}

const NAMES = (key: string) => (key === 'codex' ? 'Codex' : 'Claude Code')

const shown = (sessions: SessionUsage[], taskId: number | undefined, now = NOW) =>
  usageFigures(sessions, taskId, now, NAMES).map(
    (figure) => `${figure.label} ${figure.percentage}%`,
  )

test('shows context, 5-hour and week use', () => {
  const sessions = [
    session(1, {
      context_percentage: 8,
      five_hour: limit(23),
      seven_day: limit(41),
    }),
  ]

  assert.deepEqual(shown(sessions, 1), ['Context 8%', '5h 23%', 'Week 41%'])
})

test('shows a figure of zero', () => {
  assert.deepEqual(shown([session(1, { context_percentage: 0 })], 1), ['Context 0%'])
})

test('shows nothing when nothing is known', () => {
  assert.deepEqual(shown([], 1), [])
  assert.deepEqual(shown([session(1, null)], 1), [])
  assert.deepEqual(shown([session(1, {})], 1), [])
})

test("shows the context of the shown Task's Session only", () => {
  const sessions = [session(1, { context_percentage: 11 }), session(2, { context_percentage: 22 })]

  assert.deepEqual(shown(sessions, 1), ['Context 11%'])
  assert.deepEqual(shown(sessions, 2), ['Context 22%'])
  assert.deepEqual(shown(sessions, 3), [])
  assert.deepEqual(shown(sessions, undefined), [])
})

test("shows other Sessions' limits to a Task with no Session", () => {
  const sessions = [session(1, { context_percentage: 11, five_hour: limit(23) })]

  assert.deepEqual(shown(sessions, 2), ['5h 23%'])
  assert.deepEqual(shown(sessions, undefined), ['5h 23%'])
})

test('takes each limit from the latest report that holds it', () => {
  const sessions = [
    session(1, { five_hour: limit(10, 3), seven_day: limit(40, 1) }),
    session(2, { five_hour: limit(20, 2) }),
    session(3, { seven_day: limit(30, 2) }),
  ]

  assert.deepEqual(shown(sessions, 1), ['5h 20%', 'Week 40%'])
  assert.deepEqual(shown([...sessions].reverse(), 2), ['5h 20%', 'Week 40%'])
})

test('drops a limit once its reset time has passed', () => {
  const sessions = [
    session(1, {
      context_percentage: 8,
      five_hour: limit(23, 1, 1),
      seven_day: limit(41, 1, 2),
    }),
  ]

  assert.deepEqual(shown(sessions, 1, NOW + 3_599_999), ['Context 8%', '5h 23%', 'Week 41%'])
  assert.deepEqual(shown(sessions, 1, NOW + 3_600_000), ['Context 8%', 'Week 41%'])
  assert.deepEqual(shown(sessions, 1, NOW + 7_200_000), ['Context 8%'])
})

test('passes over an expired report for an older one still running', () => {
  const sessions = [
    session(1, { five_hour: limit(90, 1, -0.5) }),
    session(2, { five_hour: limit(10, 2, 1) }),
  ]

  assert.deepEqual(shown(sessions, 1), ['5h 10%'])
})

test('shows the model of the Task’s own Session, not another’s', () => {
  const sessions = [session(1, { model: 'Opus 4.1' }), session(2, { model: 'Sonnet 4' })]

  assert.equal(usageModel(sessions, 1), 'Opus 4.1')
  assert.equal(usageModel(sessions, 2), 'Sonnet 4')
})

test('shows no model while it is unknown', () => {
  assert.equal(usageModel([], 1), undefined)
  assert.equal(usageModel([session(1, null)], 1), undefined)
  assert.equal(usageModel([session(1, { model: null })], 1), undefined)
  assert.equal(usageModel([session(1, { model: '' })], 1), undefined)
  assert.equal(usageModel([session(2, { model: 'Opus 4.1' })], 1), undefined)
  assert.equal(usageModel([session(1, { model: 'Opus 4.1' })], undefined), undefined)
})

test("keeps each Agent's limits apart, naming them once more than one has figures", () => {
  const sessions = [
    session(1, { five_hour: limit(20), seven_day: limit(40) }),
    session(2, { five_hour: limit(7, 2) }, 'codex'),
  ]

  assert.deepEqual(shown(sessions, 1), [
    'Claude Code 5h 20%',
    'Claude Code Week 40%',
    'Codex 5h 7%',
  ])
  assert.deepEqual(shown(sessions, 2), [
    'Codex 5h 7%',
    'Claude Code 5h 20%',
    'Claude Code Week 40%',
  ])
})

test("one Agent's newer report does not replace another Agent's limit", () => {
  const sessions = [
    session(1, { five_hour: limit(90, 5) }),
    session(2, { five_hour: limit(3, 1) }, 'codex'),
  ]

  assert.deepEqual(shown(sessions, undefined), ['Claude Code 5h 90%', 'Codex 5h 3%'])
})

test('names no Agent while only one has limits to show', () => {
  const sessions = [
    session(1, { context_percentage: 4 }),
    session(2, { five_hour: limit(7) }, 'codex'),
  ]

  assert.deepEqual(shown(sessions, 1), ['Context 4%', '5h 7%'])
})

test('each plan limit carries its reset time, for either Agent, and context has none', () => {
  const sessions = [
    session(1, { context_percentage: 8, five_hour: limit(23, 1, 2), seven_day: limit(41, 1, 30) }),
    session(2, { five_hour: limit(5, 1, 3) }, 'codex'),
  ]

  const figures = usageFigures(sessions, 1, NOW, NAMES)

  assert.deepEqual(
    figures.map((f) => [f.label, f.resetsAt]),
    [
      ['Context', undefined],
      ['Claude Code 5h', at(2)],
      ['Claude Code Week', at(30)],
      ['Codex 5h', at(3)],
    ],
  )
})

test('a reset time is the time of day today, and with the weekday on another day', () => {
  const now = new Date(2026, 0, 10, 9, 0).getTime()

  assert.equal(resetText(new Date(2026, 0, 10, 14, 5).toISOString(), now), '14:05')
  assert.equal(resetText(new Date(2026, 0, 12, 7, 30).toISOString(), now), 'Mon 07:30')
})

const shortShown = (sessions: SessionUsage[], taskId: number | undefined) =>
  usageFigures(sessions, taskId, NOW, NAMES, true).map(
    (figure) => `${figure.label} ${figure.percentage}%`,
  )

test('short labels are Ctx, 5h and Wk', () => {
  const sessions = [
    session(1, { context_percentage: 8, five_hour: limit(23), seven_day: limit(41) }),
  ]

  assert.deepEqual(shortShown(sessions, 1), ['Ctx 8%', '5h 23%', 'Wk 41%'])
})

test('short labels name each Agent on its first figure only', () => {
  const sessions = [
    session(1, { context_percentage: 8, five_hour: limit(23), seven_day: limit(41) }),
    session(2, { five_hour: limit(5), seven_day: limit(9) }, 'codex'),
  ]

  assert.deepEqual(shortShown(sessions, 1), [
    'Ctx 8%',
    'Claude Code 5h 23%',
    'Wk 41%',
    'Codex 5h 5%',
    'Wk 9%',
  ])
})

test('short labels name no Agent when one has figures', () => {
  const sessions = [
    session(1, { five_hour: limit(23) }),
    session(2, { five_hour: null, seven_day: null }, 'codex'),
  ]

  assert.deepEqual(shortShown(sessions, 1), ['5h 23%'])
})

test("the plan limits can be left out, or be those of the Session's own Agent only", () => {
  const sessions = [
    session(1, { context_percentage: 5, five_hour: limit(10) }),
    session(2, { context_percentage: 6, five_hour: limit(20) }, 'codex'),
  ]
  const labels = (taskId: number, limitsShown: 'own' | 'none') =>
    usageFigures(sessions, taskId, NOW, NAMES, false, limitsShown).map(
      (figure) => `${figure.label} ${figure.percentage}%`,
    )

  assert.deepEqual(labels(1, 'own'), ['Context 5%', '5h 10%'])
  assert.deepEqual(labels(2, 'own'), ['Context 6%', '5h 20%'])
  assert.deepEqual(labels(2, 'none'), ['Context 6%'])
  // A Task with no live Session has no Agent of its own to go by.
  assert.deepEqual(labels(9, 'own'), ['Claude Code 5h 10%', 'Codex 5h 20%'])
})
