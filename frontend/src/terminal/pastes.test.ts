import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  handleDragOver,
  handleDrop,
  handlePaste,
  sizeRefusal,
  type DragEventLike,
  type PasteEvent,
} from './pastes.ts'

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

function drag(type: string, types: string[], files: File[] = []) {
  const seen = { prevented: false, stopped: false }
  const data = { types, files, dropEffect: 'none' }
  const event: DragEventLike = {
    dataTransfer: data,
    preventDefault: () => (seen.prevented = true),
    stopPropagation: () => (seen.stopped = true),
  }
  const taken: File[][] = []
  if (type === 'drop') handleDrop(event, (files) => taken.push(files))
  else handleDragOver(event)
  return { ...seen, taken, effect: data.dropEffect }
}

test('allows files to be dragged over, so that the browser does not open them', () => {
  assert.deepEqual(drag('dragover', ['Files']), {
    prevented: true,
    stopped: true,
    taken: [],
    effect: 'copy',
  })
})

test('hands dropped files to take, and keeps the browser from opening them', () => {
  assert.deepEqual(drag('drop', ['Files'], [image]), {
    prevented: true,
    stopped: true,
    taken: [[image]],
    effect: 'none',
  })
})

test('keeps the browser from opening a drop of files that gives none', () => {
  assert.deepEqual(drag('drop', ['Files']), {
    prevented: true,
    stopped: true,
    taken: [],
    effect: 'none',
  })
})

test('leaves dragged text alone', () => {
  const untouched = { prevented: false, stopped: false, taken: [], effect: 'none' }
  assert.deepEqual(drag('dragover', ['text/plain']), untouched)
  assert.deepEqual(drag('drop', ['text/plain', 'text/uri-list']), untouched)
})

test('refuses a file over 30 MB, and takes one of exactly that', () => {
  assert.equal(sizeRefusal(30 * 1024 * 1024), null)
  assert.equal(sizeRefusal(30 * 1024 * 1024 + 1), 'Files can be at most 30 MB.')
})
