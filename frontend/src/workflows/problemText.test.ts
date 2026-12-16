import assert from 'node:assert/strict'
import { test } from 'node:test'
import { problemParts } from './problemText.ts'

test('a message with no indented line is one text that keeps its line breaks', () => {
  assert.deepEqual(problemParts('one\ntwo'), [{ kind: 'text', text: 'one\ntwo' }])
})

test('indented lines are YAML, without the indent that set them apart', () => {
  const message = [
    'An Issue step only comments now.',
    "Step 'a' is an Issue step with `add`. Replace it with:",
    '  - id: a',
    '    type: task',
    '    add: [x]',
    'and, as it also comments, keep the comment:',
    '  - id: a-comment',
  ].join('\n')

  assert.deepEqual(problemParts(message), [
    {
      kind: 'text',
      text: "An Issue step only comments now.\nStep 'a' is an Issue step with `add`. Replace it with:",
    },
    { kind: 'code', text: '- id: a\n  type: task\n  add: [x]' },
    { kind: 'text', text: 'and, as it also comments, keep the comment:' },
    { kind: 'code', text: '- id: a-comment' },
  ])
})

test('a blank line inside the YAML stays and one after it goes', () => {
  assert.deepEqual(problemParts('x\n  a: 1\n\n  b: 2\n\ny'), [
    { kind: 'text', text: 'x' },
    { kind: 'code', text: 'a: 1\n\nb: 2' },
    { kind: 'text', text: 'y' },
  ])
})
