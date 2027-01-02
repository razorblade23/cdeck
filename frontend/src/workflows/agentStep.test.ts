import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  assessChoices,
  addOutputField,
  addAssess,
  chooseGrant,
  chooseMcpServer,
  chooseValue,
  readAgent,
  removeOutputField,
  removeAssess,
  removeValue,
  requiredChoices,
  renameOutputField,
  setChangesFiles,
  setFieldType,
  setLimit,
  setPullRequestBody,
  setQuestions,
  setRequired,
  setAssessField,
  setSuggestField,
  typedNumber,
} from './agentStep.ts'
import { setText, typed } from './fieldEdits.ts'
import { type Edit, editYaml, type Path } from './yamlEdit.ts'

const triage = readFileSync(new URL('./fixtures/pipeline.yaml', import.meta.url), 'utf8')

const TRIAGE = ['steps', 0]
const IMPLEMENT = ['steps', 1, 'cases', 'ready_for_agent', 1, 'cases', 'go', 2]

const edited = (text: string, ...edits: Edit[]): string => {
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text!
}

/** The reference file with one stretch of it, found once, written otherwise. */
const triageWith = (written: string, instead: string, from = triage): string => {
  assert.equal(from.split(written).length, 2, `once in the file: ${written}`)
  return from.replace(written, () => instead)
}

test('every field of an Agent step is read', () => {
  const implement = readAgent(triage, IMPLEMENT)
  assert.equal(implement.skill, 'mattpocock-skills:implement')
  assert.match(implement.prompt!, /^Implement the Issue below/)
  assert.equal(implement.model, null)
  assert.equal(implement.changesFiles, true)
  assert.deepEqual(implement.grants, ['python', 'node', 'tests'])
  assert.deepEqual(implement.definedGrants, ['python', 'node', 'tests'])
  assert.deepEqual(implement.limits, { minutes: '60', usd: '10', turns: null })
  assert.deepEqual(implement.output, [
    {
      name: 'outcome',
      type: 'choice',
      values: ['done', 'needs_info', 'blocked'],
      required: true,
    },
    { name: 'summary', type: 'string', values: [], required: true },
  ])
  assert.deepEqual(implement.failsOn, {})
  assert.deepEqual(implement.askWhen, { outcome: ['needs_info'] })
  assert.equal(implement.questions, 'summary')
  assert.equal(readAgent(triage, TRIAGE).changesFiles, false)
})

test('skill, prompt and model are written, the prompt staying a block', () => {
  const at = (key: string): Path => [...IMPLEMENT, key]
  assert.equal(
    edited(triage, setText(at('skill'), 'implement', true)),
    triageWith('skill: mattpocock-skills:implement', 'skill: implement'),
  )
  assert.equal(
    edited(triage, setText(at('model'), 'opus', true)),
    triageWith(
      'summary: { type: string, description: "What was done, or your questions" }\n' +
        '                # Carrying on without answering only reaches the Notify step below.\n' +
        '                ask: { when: { outcome: [needs_info] }, questions: summary }\n',
      'summary: { type: string, description: "What was done, or your questions" }\n' +
        '                # Carrying on without answering only reaches the Notify step below.\n' +
        '                ask: { when: { outcome: [needs_info] }, questions: summary }\n' +
        '                model: opus\n',
    ),
  )
  const prompt = readAgent(triage, IMPLEMENT).prompt!
  assert.equal(
    edited(triage, setText(at('prompt'), prompt.replace('Run one', 'Run a'), true)),
    triageWith('Run one `cd`', 'Run a `cd`'),
  )
})

test('changes files is written only when off', () => {
  assert.equal(
    edited(triage, setChangesFiles(TRIAGE, true)),
    triageWith('    changes_files: false\n', ''),
  )
  assert.equal(
    edited(triage, setChangesFiles(IMPLEMENT, false)).split('changes_files: false').length,
    3,
  )
  assert.equal(edited(triage, setChangesFiles(IMPLEMENT, true)), triage)
})

test('a Grant is chosen for a Step and removed from it, the list going with its last', () => {
  assert.equal(
    edited(triage, ...chooseGrant(triage, TRIAGE, 'tests', true)),
    triageWith('grants: [python]\n', 'grants: [python, tests]\n'),
  )
  assert.equal(
    edited(triage, ...chooseGrant(triage, IMPLEMENT, 'node', false)),
    triageWith('grants: [python, node, tests]', 'grants: [python, tests]'),
  )
  assert.equal(
    edited(triage, ...chooseGrant(triage, TRIAGE, 'python', false)),
    triageWith('    grants: [python]\n', ''),
  )
  assert.deepEqual(chooseGrant(triage, TRIAGE, 'python', true), [])
  const bare = 'steps:\n  - id: a\n    type: agent\n'
  assert.equal(
    edited(bare, ...chooseGrant(bare, ['steps', 0], 'tests', true)),
    `${bare}    grants: [tests]\n`,
  )
})

test('a limit is set, changed and removed, the block going with its last', () => {
  assert.equal(
    edited(triage, setLimit(triage, IMPLEMENT, 'turns', 20)),
    triageWith('limits: { minutes: 60, usd: 10 }', 'limits: { minutes: 60, usd: 10, turns: 20 }'),
  )
  assert.equal(
    edited(triage, setLimit(triage, IMPLEMENT, 'usd', 2.5)),
    triageWith('usd: 10 }', 'usd: 2.5 }'),
  )
  const one = edited(triage, setLimit(triage, IMPLEMENT, 'usd', null))
  assert.equal(one, triageWith('limits: { minutes: 60, usd: 10 }', 'limits: { minutes: 60 }'))
  assert.equal(
    edited(one, setLimit(one, IMPLEMENT, 'minutes', null)),
    triageWith('                limits: { minutes: 60, usd: 10 }\n', ''),
  )
  assert.equal(edited(triage, setLimit(triage, TRIAGE, 'usd', null)), triage)
})

test('a limit emptied and typed again keeps its place', () => {
  let held = null
  let text = triage
  for (const value of [6, null, 6, 60]) {
    held = typed(held, text, setLimit(text, IMPLEMENT, 'minutes', value))
    text = held.made
  }
  assert.equal(text, triage)
})

test('only a plain number is taken for one', () => {
  assert.equal(typedNumber('15'), 15)
  assert.equal(typedNumber(' 2.5 '), 2.5)
  assert.equal(typedNumber('1.'), 1)
  assert.equal(typedNumber(''), null)
  for (const other of ['a', '.', '1e3', '1,5', '1:30', '9'.repeat(30)]) {
    assert.equal(typedNumber(other), undefined, other)
  }
})

const OUTCOME_ENUM = 'enum: [done, needs_info, blocked] }'
const ASKING = '                ask: { when: { outcome: [needs_info] }, questions: summary }\n'
const BARE = 'steps:\n  - id: a\n    type: agent\n'
const A = ['steps', 0]

test('a first output field makes the output, and a next one is required too', () => {
  const one = edited(BARE, ...addOutputField(BARE, A))
  assert.equal(
    one,
    `${BARE}    output:\n      type: object\n      required: [field1]\n` +
      '      properties:\n        field1:\n          type: string\n',
  )
  assert.deepEqual(readAgent(edited(one, ...addOutputField(one, A)), A).output, [
    { name: 'field1', type: 'string', values: [], required: true },
    { name: 'field2', type: 'string', values: [], required: true },
  ])
  assert.equal(
    edited(triage, ...addOutputField(triage, IMPLEMENT)),
    triageWith(
      'required: [outcome, summary]',
      'required: [outcome, summary, field1]',
      triageWith(
        'description: "What was done, or your questions" }\n',
        'description: "What was done, or your questions" }\n' +
          '                    field1:\n                      type: string\n',
      ),
    ),
  )
})

test('a field is renamed wherever the Step names it', () => {
  assert.equal(
    edited(triage, ...renameOutputField(triage, IMPLEMENT, 'outcome', 'result')),
    triageWith(
      'required: [outcome, summary]',
      'required: [result, summary]',
      triageWith(
        'outcome: { type: string, enum: [done',
        'result: { type: string, enum: [done',
        triageWith(ASKING, ASKING.replace('outcome', 'result')),
      ),
    ),
  )
  const summary = edited(triage, ...renameOutputField(triage, IMPLEMENT, 'summary', 'report'))
  assert.equal(readAgent(summary, IMPLEMENT).questions, 'report')
  const failing = `${BARE}    output: { type: object, properties: { x: {} } }\n    fails_on: { x: [y] }\n`
  assert.equal(
    edited(failing, ...renameOutputField(failing, A, 'x', 'z')),
    failing.replaceAll('x:', 'z:'),
  )
  assert.deepEqual(renameOutputField(triage, IMPLEMENT, 'outcome', 'outcome'), [])
  assert.deepEqual(renameOutputField(triage, IMPLEMENT, 'outcome', ''), [])
  const taken = editYaml(triage, ...renameOutputField(triage, IMPLEMENT, 'outcome', 'summary'))
  assert.match(taken.reason!, /already a `summary`/)
})

test('a changed type keeps the keywords the form does not show', () => {
  assert.equal(
    edited(triage, ...setFieldType(triage, IMPLEMENT, 'summary', 'choice')),
    triageWith('questions" }', 'questions", enum: [] }'),
  )
  assert.equal(
    edited(triage, ...setFieldType(triage, IMPLEMENT, 'summary', 'integer')),
    triageWith(
      'summary: { type: string, description: "What was done',
      'summary: { type: integer, description: "What was done',
    ),
  )
  assert.equal(
    edited(triage, ...setFieldType(triage, IMPLEMENT, 'outcome', 'string')),
    triageWith(`outcome: { type: string, ${OUTCOME_ENUM}`, 'outcome: { type: string }'),
  )
  assert.deepEqual(setFieldType(triage, IMPLEMENT, 'outcome', 'choice'), [])
  const untyped = `${BARE}    output:\n      type: object\n      properties:\n        x:\n`
  assert.equal(readAgent(untyped, A).output[0].type, null)
  assert.equal(
    edited(untyped, ...setFieldType(untyped, A, 'x', 'boolean')),
    `${untyped.slice(0, -1)}\n          type: boolean\n`,
  )
})

test("a choice's values are edited in its enum", () => {
  const values = [...IMPLEMENT, 'output', 'properties', 'outcome', 'enum']
  assert.equal(
    edited(triage, { op: 'insert', path: values, value: 'partly' }),
    triageWith(OUTCOME_ENUM, 'enum: [done, needs_info, blocked, partly] }'),
  )
})

test('a field is made required and no longer so', () => {
  const optional = edited(triage, ...setRequired(triage, IMPLEMENT, 'summary', false))
  assert.equal(optional, triageWith('required: [outcome, summary]', 'required: [outcome]'))
  assert.equal(edited(optional, ...setRequired(optional, IMPLEMENT, 'summary', true)), triage)
})

test('a removed field leaves the others and the keywords the form does not show', () => {
  assert.equal(
    edited(triage, ...removeOutputField(triage, IMPLEMENT, 'summary')),
    triageWith(
      '                    summary: { type: string, description: "What was done, or your questions" }\n',
      '',
      triageWith('required: [outcome, summary]', 'required: [outcome]'),
    ),
  )
  const one = edited(BARE, ...addOutputField(BARE, A))
  assert.equal(edited(one, ...removeOutputField(one, A, 'field1')), BARE)
  const strict = one.replace('type: object\n', 'type: object\n      additionalProperties: false\n')
  assert.equal(
    edited(strict, ...removeOutputField(strict, A, 'field1')),
    `${BARE}    output:\n      type: object\n      additionalProperties: false\n`,
  )
})

test('values that fail the Step are chosen and removed', () => {
  const one = edited(
    triage,
    ...chooseValue(triage, IMPLEMENT, 'failsOn', 'outcome', 'blocked', true),
  )
  assert.equal(
    one,
    triageWith(
      ASKING,
      `${ASKING}                fails_on:\n                  outcome: [blocked]\n`,
    ),
  )
  const two = edited(one, ...chooseValue(one, IMPLEMENT, 'failsOn', 'outcome', 'done', true))
  assert.deepEqual(readAgent(two, IMPLEMENT).failsOn, {
    outcome: ['blocked', 'done'],
  })
  assert.equal(edited(two, ...removeValue(two, IMPLEMENT, 'failsOn', 'outcome', 1)), one)
  assert.equal(edited(one, ...removeValue(one, IMPLEMENT, 'failsOn', 'outcome', 0)), triage)
  assert.equal(
    edited(one, ...chooseValue(one, IMPLEMENT, 'failsOn', 'outcome', 'blocked', false)),
    triage,
  )
})

test('what means the Step is asking, and where its questions are, are written in ask', () => {
  assert.equal(
    edited(triage, ...chooseValue(triage, IMPLEMENT, 'askWhen', 'outcome', 'blocked', true)),
    triageWith(ASKING, ASKING.replace('[needs_info]', '[needs_info, blocked]')),
  )
  const noWhen = edited(
    triage,
    ...chooseValue(triage, IMPLEMENT, 'askWhen', 'outcome', 'needs_info', false),
  )
  assert.equal(noWhen, triageWith(ASKING, '                ask: { questions: summary }\n'))
  assert.equal(edited(noWhen, ...setQuestions(noWhen, IMPLEMENT, '')), triageWith(ASKING, ''))
  assert.equal(
    edited(triage, ...setQuestions(triage, IMPLEMENT, 'other')),
    triageWith(ASKING, ASKING.replace('summary', 'other')),
  )
  assert.equal(
    edited(BARE, ...setQuestions(BARE, A, 'comment')),
    `${BARE}    ask:\n      questions: comment\n`,
  )
  assert.deepEqual(setQuestions(BARE, A, ''), [])
})

test('an edit that would touch what an alias repeats is refused whole', () => {
  const text =
    'o: &o { type: object, required: [x], properties: { x: { type: string } } }\n' +
    'steps:\n  - id: a\n    type: agent\n    output: *o\n'
  assert.equal(readAgent(text, A).output[0].name, 'x')
  for (const edits of [
    addOutputField(text, A),
    renameOutputField(text, A, 'x', 'y'),
    setFieldType(text, A, 'x', 'number'),
    setRequired(text, A, 'x', false),
    removeOutputField(text, A, 'x'),
  ]) {
    assert.match(editYaml(text, ...edits).reason!, /anchor or alias/)
  }
})

const ASSESSED =
  '# kept\n' +
  'steps:\n' +
  '  - id: a # the step\n' +
  '    type: agent\n' +
  '    prompt: Decide.\n' +
  '    custom: kept\n' +
  '    output:\n' +
  '      type: object\n' +
  '      required: [outcome, why]\n' +
  '      properties:\n' +
  '        outcome: { type: string, enum: [a, b] }\n' +
  '        kind: { type: string }\n' +
  '        why: { type: string }\n' +
  '        near: { type: array, items: { type: integer } }\n'

const T = ['steps', 0]

const NO_SUGGESTION = { value: null, reason: null, related: null }

test('an assessment is added empty, filled in, changed and removed, the rest staying', () => {
  assert.equal(readAgent(ASSESSED, T).assess, null)
  const added = edited(ASSESSED, ...addAssess(T))
  assert.equal(
    added,
    `${ASSESSED}    assess:\n      when: {}\n      kind: ""\n      reason: ""\n`,
  )
  assert.deepEqual(readAgent(added, T).assess, {
    when: {},
    kind: '',
    effort: null,
    areas: null,
    reason: '',
    note: null,
    overlaps: null,
    suggest: NO_SUGGESTION,
  })
  let text = added
  text = edited(text, ...chooseValue(text, T, 'assessWhen', 'outcome', 'a', true))
  text = edited(text, ...setAssessField(text, T, 'kind', 'kind'))
  text = edited(text, ...setAssessField(text, T, 'reason', 'why'))
  text = edited(text, ...setAssessField(text, T, 'overlaps', 'near'))
  assert.deepEqual(readAgent(text, T).assess, {
    when: { outcome: ['a'] },
    kind: 'kind',
    effort: null,
    areas: null,
    reason: 'why',
    note: null,
    overlaps: 'near',
    suggest: NO_SUGGESTION,
  })
  assert.ok(
    text.startsWith('# kept\n') && text.includes('# the step') && text.includes('custom: kept'),
  )
  const cleared = edited(text, ...setAssessField(text, T, 'overlaps', ''))
  assert.equal(readAgent(cleared, T).assess!.overlaps, null)
  assert.ok(!cleared.includes('overlaps'))
  assert.deepEqual(setAssessField(added, T, 'overlaps', ''), [])
  assert.deepEqual(setAssessField(added, T, 'effort', ''), [])
  const noted = edited(text, ...setAssessField(text, T, 'note', 'found'))
  assert.equal(readAgent(noted, T).assess!.note, 'found')
  assert.ok(!edited(noted, ...setAssessField(noted, T, 'note', '')).includes('note:'))
  assert.equal(edited(text, ...removeAssess(T)), ASSESSED)
})

test('the fields of a suggestion are named, renamed and taken out with it', () => {
  const added = edited(ASSESSED, ...addAssess(T))
  let text = edited(added, ...setSuggestField(added, T, 'value', 'outcome'))
  text = edited(text, ...setSuggestField(text, T, 'reason', 'why'))
  assert.deepEqual(readAgent(text, T).assess!.suggest, {
    value: 'outcome',
    reason: 'why',
    related: null,
  })
  const renamed = edited(text, ...renameOutputField(text, T, 'why', 'because'))
  assert.equal(readAgent(renamed, T).assess!.suggest.reason, 'because')
  const one = edited(text, ...setSuggestField(text, T, 'value', ''))
  assert.equal(edited(one, ...setSuggestField(one, T, 'reason', '')), added)
  assert.deepEqual(setSuggestField(added, T, 'related', ''), [])
})

test('the last value of an assessment keeps its when, which is required', () => {
  const one = edited(
    ASSESSED,
    ...addAssess(T),
    ...chooseValue(ASSESSED, T, 'assessWhen', 'outcome', 'a', true),
  )
  assert.equal(
    edited(one, ...removeValue(one, T, 'assessWhen', 'outcome', 0)),
    edited(ASSESSED, ...addAssess(T)),
  )
  assert.equal(
    edited(one, ...chooseValue(one, T, 'assessWhen', 'outcome', 'a', false)),
    edited(ASSESSED, ...addAssess(T)),
  )
})

test('a field is renamed in the assessment, and removed from it not at all', () => {
  const text = edited(
    ASSESSED,
    ...addAssess(T),
    ...chooseValue(ASSESSED, T, 'assessWhen', 'outcome', 'a', true),
    ...setAssessField(ASSESSED, T, 'kind', 'kind'),
    ...setAssessField(ASSESSED, T, 'reason', 'why'),
    ...setAssessField(ASSESSED, T, 'overlaps', 'near'),
  )
  const renamed = (from: string, to: string) =>
    readAgent(edited(text, ...renameOutputField(text, T, from, to)), T).assess!
  assert.deepEqual(renamed('outcome', 'verdict').when, { verdict: ['a'] })
  assert.equal(renamed('kind', 'sort').kind, 'sort')
  assert.equal(renamed('why', 'because').reason, 'because')
  assert.equal(renamed('near', 'close').overlaps, 'close')
  const removed = edited(text, ...removeOutputField(text, T, 'why'))
  assert.equal(readAgent(removed, T).assess!.reason, 'why')
})

test('only required choice fields can be tested by assess.when and ask.when', () => {
  const field = (name: string, type: string, required: boolean, values: string[] = []) => ({
    name,
    type: type as 'string',
    required,
    values,
  })
  const output = [
    field('track', 'choice', true, ['small', 'large']),
    field('optional', 'choice', false, ['a']),
    field('why', 'string', true),
    field('flag', 'boolean', true),
  ]
  assert.deepEqual(
    requiredChoices(output).map((f) => f.name),
    ['track'],
  )
})

const WITH_SERVERS = `mcp_servers:
  # the Kodi one
  kodi:
    command: [kodi-mcp]
  other: { command: [x] }
steps:
  - id: a
    type: agent
    mcp_servers: [kodi]
  - id: b
    type: agent
`

test('the MCP servers a Step names and those the file defines are read', () => {
  const [first, second] = [0, 1].map((i) => readAgent(WITH_SERVERS, ['steps', i]))
  assert.deepEqual(first.mcpServers, ['kodi'])
  assert.deepEqual(first.definedMcpServers, ['kodi', 'other'])
  assert.deepEqual(second.mcpServers, [])
  assert.deepEqual(readAgent(triage, TRIAGE).definedMcpServers, [])
})

test('an MCP server is ticked and unticked on a Step, keeping comments', () => {
  assert.equal(
    edited(WITH_SERVERS, ...chooseMcpServer(WITH_SERVERS, ['steps', 0], 'other', true)),
    WITH_SERVERS.replace('[kodi]', '[kodi, other]'),
  )
  assert.equal(
    edited(WITH_SERVERS, ...chooseMcpServer(WITH_SERVERS, ['steps', 1], 'kodi', true)),
    WITH_SERVERS.replace(
      '  - id: b\n    type: agent\n',
      '  - id: b\n    type: agent\n    mcp_servers: [kodi]\n',
    ),
  )
  // The last one takes the key with it.
  assert.equal(
    edited(WITH_SERVERS, ...chooseMcpServer(WITH_SERVERS, ['steps', 0], 'kodi', false)),
    WITH_SERVERS.replace('    mcp_servers: [kodi]\n', ''),
  )
  assert.deepEqual(chooseMcpServer(WITH_SERVERS, ['steps', 0], 'kodi', true), [])
})

test('an MCP server list with an anchor is left to the YAML view', () => {
  const text =
    'steps:\n  - id: a\n    type: agent\n    mcp_servers: &m [kodi]\n  - id: b\n    type: agent\n    mcp_servers: *m\n'
  const result = editYaml(text, ...chooseMcpServer(text, ['steps', 1], 'x', true))
  assert.match(result.reason!, /anchor/)
})

test('the description field is read, set and cleared with the whole pull_request', () => {
  assert.equal(readAgent(BARE, A).pullRequestBody, null)
  const set = edited(BARE, ...setPullRequestBody(BARE, A, 'text'))
  assert.equal(set, `${BARE}    pull_request:\n      body: text\n`)
  assert.equal(readAgent(set, A).pullRequestBody, 'text')
  assert.equal(edited(set, ...setPullRequestBody(set, A, 'other')), set.replace('body: text', 'body: other'))
  assert.equal(edited(set, ...setPullRequestBody(set, A, '')), BARE)
  assert.deepEqual(setPullRequestBody(BARE, A, ''), [])
})

test('renaming the description field renames pull_request.body', () => {
  const one = edited(BARE, ...addOutputField(BARE, A))
  const marked = edited(one, ...setPullRequestBody(one, A, 'field1'))
  const renamed = edited(marked, ...renameOutputField(marked, A, 'field1', 'text'))
  assert.equal(readAgent(renamed, A).pullRequestBody, 'text')
})

const LISTED = `${BARE}    findings: list # the review's
    output:
      type: object
      required: [list]
      properties:
        list: { type: array }
        note: { type: string }
`

test('findings stays through edits of other fields and follows a rename of its field', () => {
  const edits = [
    ...addOutputField(LISTED, A),
    ...setRequired(LISTED, A, 'note', true),
    ...renameOutputField(LISTED, A, 'note', 'summary'),
    setLimit(LISTED, A, 'minutes', 5),
  ]
  assert.ok(edited(LISTED, ...edits).includes("    findings: list # the review's\n"))

  const renamed = edited(LISTED, ...renameOutputField(LISTED, A, 'list', 'found'))
  assert.ok(renamed.includes("    findings: found # the review's\n"))
  assert.ok(renamed.includes('found: { type: array }'))
})

const SETTLING = `${BARE}    settles: { findings: review, from: list } # the tidy-ups
    output:
      type: object
      required: [list]
      properties:
        list: { type: array }
        note: { type: string }
`

test('settles stays through edits of other fields and follows a rename of its field', () => {
  const edits = [
    ...addOutputField(SETTLING, A),
    ...renameOutputField(SETTLING, A, 'note', 'summary'),
    setLimit(SETTLING, A, 'minutes', 5),
  ]
  const line = '    settles: { findings: review, from: list } # the tidy-ups\n'
  assert.ok(edited(SETTLING, ...edits).includes(line))

  const renamed = edited(SETTLING, ...renameOutputField(SETTLING, A, 'list', 'answers'))
  assert.ok(renamed.includes('settles: { findings: review, from: answers } # the tidy-ups\n'))
  assert.ok(renamed.includes('answers: { type: array }'))
})

const BUILD =
  'steps:\n  - id: build\n    type: agent\n    prompt: Go.\n' +
  '    thinking: high # as hard as this needs\n    model: opus\n'
const BUILD_STEP = ['steps', 0]

test('the Thinking level of a step is read, written and taken out', () => {
  assert.equal(readAgent(BUILD, BUILD_STEP).thinking, 'high')
  assert.equal(readAgent(triage, IMPLEMENT).thinking, null)
  assert.equal(
    edited(BUILD, setText([...BUILD_STEP, 'thinking'], 'max', true)),
    BUILD.replace('thinking: high', 'thinking: max'),
  )
  assert.equal(readAgent(edited(BUILD, setText([...BUILD_STEP, 'thinking'], '', true)), BUILD_STEP).thinking, null)
})

test('an edit of another field leaves the Thinking level as it was written', () => {
  assert.equal(
    edited(BUILD, setText([...BUILD_STEP, 'model'], 'sonnet', true)),
    BUILD.replace('model: opus', 'model: sonnet'),
  )
})

// `fallback` is changed only in the file: the panel has no field for it, and no edit touches it.
const FALLBACK =
  '    fallback: # a second Agent\n      agent: codex\n      model: gpt-x\n' +
  '      limits: { minutes: 20, tokens: 500000 }\n'
const FALLING_BACK =
  'steps:\n  - id: build\n    type: agent\n    prompt: Go.\n    changes_files: true\n' +
  FALLBACK +
  '    limits:\n      minutes: 5\n'

test('an edit of any other field leaves fallback as it was written', () => {
  const edits = [
    setText([...BUILD_STEP, 'prompt'], 'Build.', false),
    setText([...BUILD_STEP, 'model'], 'sonnet', true),
    setText([...BUILD_STEP, 'thinking'], 'low', true),
    setChangesFiles(BUILD_STEP, false),
    setLimit(FALLING_BACK, BUILD_STEP, 'usd', 2),
    setLimit(FALLING_BACK, BUILD_STEP, 'minutes', 9),
  ]
  for (const edit of edits) {
    assert.ok(edited(FALLING_BACK, edit).includes(FALLBACK), JSON.stringify(edit))
  }
  assert.deepEqual(readAgent(FALLING_BACK, BUILD_STEP).limits, { minutes: '5', usd: null, turns: null })
})

test('a Model step with a Backend is offered no Note or suggestion field, only what it has', () => {
  const fields = ['why', 'found']
  assert.deepEqual(assessChoices(fields, null, false), ['why', 'found'])
  assert.deepEqual(assessChoices(fields, 'gone', false), ['why', 'found', 'gone'])
  assert.equal(assessChoices(fields, null, true), null)
  assert.deepEqual(assessChoices(fields, 'found', true), ['found'])
})
