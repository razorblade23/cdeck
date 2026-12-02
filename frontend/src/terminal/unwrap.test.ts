import assert from 'node:assert/strict'
import { test } from 'node:test'
import { drawnText, unwrap } from './unwrap.ts'

test('joins the hard-wrapped long command from a 43-column pane into one line', () => {
  const lines = [
    '     head -5 >/dev/null; for w in 40 60;',
    '     do echo "== width $w"; tmux',
    '     capture-pane -p -t task-71 -S -0 | cut',
  ]
  assert.equal(
    unwrap(lines, 43),
    '     head -5 >/dev/null; for w in 40 60; do echo "== width $w"; tmux capture-pane -p -t task-71 -S -0 | cut',
  )
})

test('is not tied to the sample: another indent and width', () => {
  const lines = [
    '  git commit -m "a fairly long',
    '  message that goes on and on',
    '  and ends here"',
  ]
  assert.equal(
    unwrap(lines, 32),
    '  git commit -m "a fairly long message that goes on and on and ends here"',
  )
})

test('does not join a short line with the line after it', () => {
  const lines = ['short line', '     indented']
  assert.equal(unwrap(lines, 43), 'short line\n     indented')
})

test('keeps heredocs, lists and paragraphs as drawn', () => {
  const heredoc = ['cat <<EOF > file.txt', 'first line of the doc', 'EOF']
  assert.equal(unwrap(heredoc, 80), heredoc.join('\n'))
  const list = ['- an item that fills the whole line', '- another item that is long enough']
  assert.equal(unwrap(list, 35), list.join('\n'))
  const paragraphs = ['a paragraph that fills the line xx', '', 'the next one']
  assert.equal(unwrap(paragraphs, 34), paragraphs.join('\n'))
  const numbered = ['a full line of text that is long', '1. then a numbered item']
  assert.equal(unwrap(numbered, 33), numbered.join('\n'))
})

test('does not join a less indented line, or after a separator row', () => {
  assert.equal(
    unwrap(['    a full line of text here', 'less indented'], 27),
    '    a full line of text here\nless indented',
  )
  const rule = '─'.repeat(20)
  assert.equal(unwrap([rule, 'text'], 20), `${rule}\ntext`)
})

test('a token split exactly at the column limit is joined without a space', () => {
  assert.equal(
    unwrap(['see /home/user/projects/very-lo', 'ng-name/file.txt'], 31),
    'see /home/user/projects/very-long-name/file.txt',
  )
})

test('a line one short of the column limit is joined with a space; exactly full, without', () => {
  assert.equal(
    unwrap(['aaaa bbbb cccc dddd eeee ffff', 'gggg'], 30),
    'aaaa bbbb cccc dddd eeee ffff gggg',
  )
  assert.equal(
    unwrap(['aaaa bbbb cccc dddd eeee fffff', 'gggg'], 30),
    'aaaa bbbb cccc dddd eeee fffffgggg',
  )
})

test('leaves lines alone with no known width', () => {
  assert.equal(unwrap(['aaaa', 'bbbb'], 0), 'aaaa\nbbbb')
})

test('drawnText trims line ends and trailing blank lines', () => {
  assert.equal(drawnText(['a  ', '', 'b ', '', '']), 'a\n\nb')
})
