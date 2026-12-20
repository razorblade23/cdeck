import assert from 'node:assert/strict'
import { test } from 'node:test'
import { needWarnings, startChoices, type StartingPoint } from './startingPoints.ts'

const point = (id: string, needs: Partial<StartingPoint['needs']> = {}): StartingPoint => ({
  id,
  description: `${id} does things.`,
  needs: { skills: [], grants: [], parallel_sessions: false, ...needs },
})

const ids = ['triage', 'triage-local', 'trivial', 'small', 'implement', 'breakdown']

test('every Starting point is offered after the minimal file, with its description', () => {
  const choices = startChoices(ids.map((id) => point(id)))

  assert.deepEqual(
    choices.map((c) => [c.template, c.label]),
    [[null, 'Minimal file'], ...ids.map((id) => [id, id])],
  )
  assert.equal(choices[1].description, 'triage does things.')
})

test('a Starting point lists the skills, Parallel Sessions and Grants it needs', () => {
  const [, choice] = startChoices([
    point('small', {
      skills: ['mattpocock-skills:triage'],
      parallel_sessions: true,
      grants: ['python'],
    }),
  ])

  assert.deepEqual(choice.needs, [
    'Skill mattpocock-skills:triage',
    'Parallel Sessions',
    'Grant python',
  ])
  assert.deepEqual(startChoices([point('triage-local')])[1].needs, [])
})

const project = (name: string, parallelSessions: boolean, skills: string[] | null) => ({
  name,
  parallelSessions,
  skills: skills && new Set(skills),
})

test('a need a Project lacks is a warning that names it', () => {
  const small = point('small', { skills: ['a', 'b'], parallel_sessions: true })

  assert.deepEqual(
    needWarnings(small, [project('web', false, ['a']), project('api', true, ['a', 'b'])]),
    ['Parallel Sessions is off for web.', 'Skill b is not listed for web.'],
  )
})

test('nothing is warned about when it is met, unknown, or no Starting point is chosen', () => {
  const small = point('small', { skills: ['a'], parallel_sessions: true })

  assert.deepEqual(needWarnings(small, [project('web', true, ['a'])]), [])
  assert.deepEqual(needWarnings(small, [project('web', true, null)]), [])
  assert.deepEqual(needWarnings(undefined, [project('web', false, [])]), [])
  assert.deepEqual(
    needWarnings(point('triage', { grants: ['python'] }), [project('w', false, [])]),
    [],
  )
})
