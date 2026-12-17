import assert from 'node:assert/strict'
import { test } from 'node:test'
import { sizeRefusal, sizeText, uploadInOrder, withinSize } from './files.ts'

const MB = 1024 * 1024
const file = (name: string, size = 1) => new File([new Uint8Array(size)], name)

test('refuses a file over 30 MB, and takes one of exactly that', () => {
  assert.equal(sizeRefusal(30 * MB), null)
  assert.equal(sizeRefusal(30 * MB + 1), 'Files can be at most 30 MB.')
})

test('of files chosen together, only those too large are refused, by name', () => {
  const [first, huge, last] = [file('a.txt'), file('b.zip', 30 * MB + 1), file('c.txt')]
  assert.deepEqual(withinSize([first, huge, last]), {
    taken: [first, last],
    refusals: ['Can’t attach b.zip: Files can be at most 30 MB.'],
  })
})

test('a size is in words', () => {
  const sizes = [0, 1, 1023, 1024, 1025, MB - 1, MB, 3.44 * MB, 30 * MB]
  assert.deepEqual(sizes.map(sizeText), [
    '0 bytes',
    '1 byte',
    '1023 bytes',
    '1 KB',
    '2 KB',
    '1 MB',
    '1 MB',
    '3.4 MB',
    '30 MB',
  ])
})

test('files are uploaded one after another, in order', async () => {
  const events: string[] = []
  const failed = await uploadInOrder([file('a'), file('b')], async ({ name }) => {
    events.push(`${name} begins`)
    await new Promise((resolve) => setTimeout(resolve, name === 'a' ? 5 : 0))
    events.push(`${name} ends`)
  })
  assert.deepEqual(failed, [])
  assert.deepEqual(events, ['a begins', 'a ends', 'b begins', 'b ends'])
})

test('one that fails stops none, and trying again sends only those that failed', async () => {
  const sent: string[] = []
  let broken = true
  const upload = async ({ name }: File) => {
    sent.push(name)
    if (broken && name !== 'b') throw new Error(`no ${name}`)
  }

  const failed = await uploadInOrder([file('a'), file('b'), file('c')], upload)
  assert.deepEqual(sent, ['a', 'b', 'c'])
  assert.deepEqual(
    failed.map(({ file, why }) => [file.name, why]),
    [
      ['a', 'no a'],
      ['c', 'no c'],
    ],
  )

  sent.length = 0
  broken = false
  assert.deepEqual(await uploadInOrder(failed.map(({ file }) => file), upload), [])
  assert.deepEqual(sent, ['a', 'c'])
})
