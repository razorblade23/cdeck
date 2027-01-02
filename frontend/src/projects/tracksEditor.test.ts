import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  addRule,
  canMoveRule,
  choicesWith,
  draftsFromTracks,
  editRule,
  mergeNote,
  moveRule,
  neverMatchLines,
  partAt,
  removeRule,
  ruleText,
  toggled,
  tracksBody,
  tracksChanged,
  type TrackBody,
} from './tracksEditor.ts'

const saved: TrackBody[] = [
  { name: 'human', workflow: 'human', kinds: ['human'], start_when_taken_on: false, merge_without_you: false },
  { name: 'gated', workflow: 'gated-small', areas: ['finance', 'auth'], start_when_taken_on: false, merge_without_you: false },
  { name: 'trivial', workflow: 'trivial', efforts: ['trivial'], start_when_taken_on: true, merge_without_you: true },
  { name: 'default', workflow: 'human', start_when_taken_on: false, merge_without_you: false },
]

const names = (rules: { name: string }[]) => rules.map((r) => r.name)
const keyOf = (name: string) => draftsFromTracks(saved).find((r) => r.name === name)!.key

describe('partAt', () => {
  it('knows the fixed first rule, the catch-all and your own', () => {
    assert.deepEqual(
      [0, 1, 2, 3].map((place) => partAt(place, 4)),
      ['first', 'own', 'own', 'catch-all'],
    )
  })
})

describe('moving', () => {
  it('moves your own rules up and down', () => {
    const drafts = draftsFromTracks(saved)
    assert.deepEqual(names(moveRule(drafts, keyOf('trivial'), -1)), [
      'human',
      'trivial',
      'gated',
      'default',
    ])
    assert.deepEqual(names(moveRule(drafts, keyOf('gated'), 1)), [
      'human',
      'trivial',
      'gated',
      'default',
    ])
  })

  it('never moves the fixed rules, nor puts one of yours above or below them', () => {
    const drafts = draftsFromTracks(saved)
    assert.equal(moveRule(drafts, keyOf('human'), 1), drafts)
    assert.equal(moveRule(drafts, keyOf('default'), -1), drafts)
    assert.equal(moveRule(drafts, keyOf('gated'), -1), drafts)
    assert.equal(moveRule(drafts, keyOf('trivial'), 1), drafts)
    assert.equal(canMoveRule(drafts, keyOf('gated'), -1), false)
    assert.equal(canMoveRule(drafts, keyOf('gated'), 1), true)
    assert.equal(canMoveRule(drafts, keyOf('human'), 1), false)
  })
})

describe('adding and removing', () => {
  it('adds a rule just above the catch-all with a free name and no condition', () => {
    const once = addRule(draftsFromTracks(saved))
    assert.deepEqual(names(once), ['human', 'gated', 'trivial', 'new-track', 'default'])
    assert.partialDeepStrictEqual(once[3], {
      kinds: [],
      efforts: [],
      areas: [],
      workflow: '',
    })
    const twice = addRule(once)
    assert.ok(names(twice).includes('new-track-2'))
    assert.equal(new Set(twice.map((r) => r.key)).size, twice.length)
  })

  it('removes your own rules and keeps the fixed ones', () => {
    const drafts = draftsFromTracks(saved)
    assert.deepEqual(names(removeRule(drafts, keyOf('gated'))), ['human', 'trivial', 'default'])
    assert.equal(removeRule(drafts, keyOf('human')), drafts)
    assert.equal(removeRule(drafts, keyOf('default')), drafts)
  })
})

describe('editing', () => {
  it('changes any part of your own rule', () => {
    const drafts = editRule(draftsFromTracks(saved), keyOf('gated'), {
      name: 'careful',
      kinds: ['design'],
      workflow: 'x',
    })
    assert.partialDeepStrictEqual(drafts[1], {
      name: 'careful',
      kinds: ['design'],
      workflow: 'x',
    })
  })

  it('switches Start when taken on for your own rules and the catch-all, not the first', () => {
    const drafts = draftsFromTracks(saved)
    const on = { startWhenTakenOn: true }
    assert.equal(editRule(drafts, keyOf('gated'), on)[1].startWhenTakenOn, true)
    const caught = editRule(drafts, keyOf('default'), { ...on, workflow: 'w' })
    assert.equal(caught[3].startWhenTakenOn, true)
    assert.equal(tracksBody(caught)[3].start_when_taken_on, true)
    assert.equal(editRule(drafts, keyOf('human'), on), drafts)
  })

  it('keeps the catch-all its name and conditions, and leaves the first rule alone', () => {
    const drafts = draftsFromTracks(saved)
    const caught = editRule(drafts, keyOf('default'), {
      name: 'other',
      kinds: ['a'],
      workflow: 'w',
    })
    assert.partialDeepStrictEqual(caught[3], {
      name: 'default',
      kinds: [],
      workflow: 'w',
    })
    assert.equal(editRule(drafts, keyOf('human'), { workflow: 'w' }), drafts)
  })
})

describe('the body', () => {
  it('leaves out a part with nothing in it', () => {
    assert.deepEqual(tracksBody(draftsFromTracks(saved))[2], {
      name: 'trivial',
      workflow: 'trivial',
      kinds: null,
      efforts: ['trivial'],
      areas: null,
      start_when_taken_on: true,
      merge_without_you: true,
      priority: 'normal',
    })
  })

  it('sends back the switch a Track has, and off for a new one', () => {
    const sent = tracksBody(addRule(draftsFromTracks(saved)))
    assert.deepEqual(
      sent.map((rule) => [rule.name, rule.start_when_taken_on]),
      [
        ['human', false],
        ['gated', false],
        ['trivial', true],
        ['new-track', false],
        ['default', false],
      ],
    )
  })

  it('sends the switch off for a Track whose Workflow is human, and keeps it in the form', () => {
    const human = editRule(draftsFromTracks(saved), keyOf('trivial'), { workflow: 'human' })
    assert.equal(tracksBody(human)[2].start_when_taken_on, false)
    const back = editRule(human, keyOf('trivial'), { workflow: 'trivial' })
    assert.equal(tracksBody(back)[2].start_when_taken_on, true)
  })

  it('is changed only when the list differs from the saved one', () => {
    const drafts = draftsFromTracks(saved)
    assert.equal(tracksChanged(drafts, saved), false)
    assert.equal(tracksChanged(moveRule(drafts, keyOf('gated'), 1), saved), true)
    assert.equal(tracksChanged(editRule(drafts, keyOf('default'), { workflow: 'w' }), saved), true)
    assert.equal(tracksChanged(addRule(drafts), saved), true)
  })
})

describe('the Priority', () => {
  const ranked = saved.map((rule, place) =>
    place === 0 ? rule : { ...rule, priority: place === 1 ? ('high' as const) : rule.priority },
  )

  it('is Normal where the list gives none, and the fixed first Track has none', () => {
    assert.deepEqual(
      tracksBody(draftsFromTracks(ranked)).map((rule) => rule.priority),
      [null, 'high', 'normal', 'normal'],
    )
    assert.equal(tracksBody(addRule(draftsFromTracks(saved)))[3].priority, 'normal')
  })

  it('can be set on your own Tracks and the catch-all, not on the first', () => {
    const drafts = draftsFromTracks(saved)
    const low = { priority: 'low' as const }
    assert.equal(editRule(drafts, keyOf('gated'), low)[1].priority, 'low')
    assert.equal(editRule(drafts, keyOf('default'), low)[3].priority, 'low')
    assert.equal(editRule(drafts, keyOf('human'), low), drafts)
  })

  it('counts as a change of the list', () => {
    const drafts = draftsFromTracks(saved)
    const urgent = editRule(drafts, keyOf('default'), { priority: 'urgent' })
    assert.equal(tracksChanged(urgent, saved), true)
    assert.equal(tracksChanged(editRule(urgent, keyOf('default'), { priority: 'normal' }), saved), false)
  })
})

describe('parts', () => {
  it('toggles a value, keeping a fixed order when given one', () => {
    assert.deepEqual(toggled(['small'], 'trivial', ['trivial', 'small', 'large']), [
      'trivial',
      'small',
    ])
    assert.deepEqual(toggled(['a'], 'b'), ['a', 'b'])
    assert.deepEqual(toggled(['a', 'b'], 'a'), ['b'])
  })

  it('offers what a rule names that no longer exists, so it can be unticked', () => {
    assert.deepEqual(choicesWith(['a', 'b'], ['b', 'gone']), ['a', 'b', 'gone'])
  })

  it('says what a rule matches in a few words', () => {
    assert.equal(ruleText({ kinds: [], efforts: [], areas: [] }), 'everything else')
    assert.equal(
      ruleText({
        kinds: ['design'],
        efforts: ['trivial', 'small'],
        areas: ['ui'],
      }),
      'Kind design, Effort trivial or small, Area ui',
    )
  })
})

describe('the never-match warning', () => {
  it('names the two rules from the saved list the API gave warnings for', () => {
    assert.deepEqual(neverMatchLines(saved, [{ place: 2, caught_by: 1 }]), [
      {
        place: 2,
        text: 'The trivial Track can never match: the gated Track above it matches all it would.',
      },
    ])
  })

  it('shows none when the API gave none, and skips a place the list does not have', () => {
    assert.deepEqual(neverMatchLines(saved, []), [])
    assert.deepEqual(neverMatchLines(saved, [{ place: 9, caught_by: 1 }]), [])
  })
})

describe('May merge without you', () => {
  const ticks = (rules: TrackBody[]) => rules.map((rule) => rule.merge_without_you)
  const drafts = draftsFromTracks(saved)
  const on = { mergeWithoutYou: true }

  it('can be ticked on your own rules and the catch-all, and never on the first', () => {
    const gated = editRule(drafts, keyOf('gated'), on)
    assert.deepEqual(ticks(tracksBody(gated)), [false, true, true, false])
    const caught = editRule(drafts, keyOf('default'), { ...on, workflow: 'w' })
    assert.equal(tracksBody(caught)[3].merge_without_you, true)
    assert.equal(editRule(drafts, keyOf('human'), on), drafts)
    assert.equal(tracksBody(addRule(drafts))[3].merge_without_you, false)
  })

  it('is sent off for a Track whose Workflow is human, and kept in the form', () => {
    const human = editRule(drafts, keyOf('trivial'), { workflow: 'human' })
    assert.equal(tracksBody(human)[2].merge_without_you, false)
    const back = editRule(human, keyOf('trivial'), { workflow: 'trivial' })
    assert.equal(tracksBody(back)[2].merge_without_you, true)
  })

  it('is a change to save, and stays as the rules are reordered', () => {
    assert.equal(tracksChanged(editRule(drafts, keyOf('gated'), on), saved), true)
    const moved = moveRule(drafts, keyOf('trivial'), -1)
    assert.deepEqual(ticks(tracksBody(moved)), [false, true, false, false])
  })

  it('says that it counts only with the switch on, and when no Run will merge', () => {
    assert.match(mergeNote(drafts, false)!.text, /only while Let Runs merge without you is on/)
    assert.equal(mergeNote(drafts, false)!.warning, false)
    assert.equal(mergeNote(drafts, true), null)
    const none = editRule(drafts, keyOf('trivial'), { mergeWithoutYou: false })
    assert.match(mergeNote(none, true)!.text, /No Run will merge/)
    assert.equal(mergeNote(none, true)!.warning, true)
    // A tick kept in the form for a Track that now runs `human` counts for nothing.
    const human = editRule(drafts, keyOf('trivial'), { workflow: 'human' })
    assert.match(mergeNote(human, true)!.text, /No Run will merge/)
  })
})
