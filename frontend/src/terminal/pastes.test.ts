import assert from 'node:assert/strict'
import { test } from 'node:test'
import { handlePaste, type PasteEvent } from './pastes.ts'

function paste(text: string, files: File[] = []) {
  const seen = { prevented: false, stopped: false }
  const event: PasteEvent = {
    clipboardData: { getData: () => text, files },
    preventDefault: () => (seen.prevented = true),
    stopPropagation: () => (seen.stopped = true),
  }
  const taken: File[][] = []
  handlePaste(event, (files) => taken.push(files))
  return { ...seen, taken }
}

const image = { name: 'a.png' } as File

test('prevents the default of a text paste, and lets xterm.js have it', () => {
  assert.deepEqual(paste('hello'), { prevented: true, stopped: false, taken: [] })
})

test('a paste with text and files is a text paste', () => {
  assert.deepEqual(paste('hello', [image]), { prevented: true, stopped: false, taken: [] })
})

test('hands a paste of files alone to take, and stops it', () => {
  assert.deepEqual(paste('', [image]), { prevented: true, stopped: true, taken: [[image]] })
})

test('leaves a paste with neither text nor files alone', () => {
  assert.deepEqual(paste(''), { prevented: false, stopped: false, taken: [] })
})

test('leaves a paste without clipboard data alone', () => {
  const seen: string[] = []
  handlePaste(
    {
      clipboardData: null,
      preventDefault: () => seen.push('prevent'),
      stopPropagation: () => seen.push('stop'),
    },
    () => seen.push('take'),
  )
  assert.deepEqual(seen, [])
})
