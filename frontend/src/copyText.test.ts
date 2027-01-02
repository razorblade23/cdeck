import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { copyText } from './copyText.ts'

/** A stand-in for the browser, which notes what was selected and copied, in order. */
function browser(
  t: TestContext,
  given: { secure: boolean; execCommand?: () => boolean; writeText?: () => Promise<void> },
) {
  const did: string[] = []
  const holder = {
    textContent: '',
    style: { cssText: '' },
    remove: () => did.push('remove'),
  }
  const globals = {
    window: {
      isSecureContext: given.secure,
      getSelection: () => ({
        selectAllChildren: (of: { textContent: string }) => did.push(`select ${of.textContent}`),
        removeAllRanges: () => did.push('deselect'),
      }),
    },
    document: {
      createElement: () => holder,
      body: { append: () => did.push('append') },
      execCommand: () => {
        did.push('copy')
        return given.execCommand?.() ?? true
      },
    },
    // As over plain http: no clipboard at all.
    navigator: given.secure ? { clipboard: { writeText: given.writeText } } : {},
  }
  for (const [name, value] of Object.entries(globals)) {
    const before = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { value, configurable: true })
    t.after(() => {
      if (before) Object.defineProperty(globalThis, name, before)
      else Reflect.deleteProperty(globalThis, name)
    })
  }
  return did
}

const shown = { textContent: 'shown' } as Element

test('over https the clipboard takes the text', async (t) => {
  const did = browser(t, { secure: true, writeText: async () => {} })
  assert.equal(await copyText('tmux attach'), 'copied')
  assert.deepEqual(did, [])
})

test('a clipboard that refuses is a failure, with the text shown left selected', async (t) => {
  const did = browser(t, { secure: true, writeText: () => Promise.reject(new Error('denied')) })
  assert.equal(await copyText('tmux attach', shown), 'failed')
  assert.deepEqual(did, ['select shown'])
})

test('over plain http text that nothing shows is copied from an element that then goes', async (t) => {
  const did = browser(t, { secure: false })
  assert.equal(await copyText('tmux attach'), 'copied')
  assert.deepEqual(did, ['append', 'select tmux attach', 'copy', 'deselect', 'remove'])
})

test('over plain http the text shown is copied where it is', async (t) => {
  const did = browser(t, { secure: false })
  assert.equal(await copyText('tmux attach', shown), 'copied')
  assert.deepEqual(did, ['select shown', 'copy'])
})

test('a copy command that is refused or throws is a failure, and leaves no element', async (t) => {
  const refused = browser(t, { secure: false, execCommand: () => false })
  assert.equal(await copyText('tmux attach'), 'failed')
  assert.equal(refused.at(-1), 'remove')
  const thrown = browser(t, {
    secure: false,
    execCommand: () => {
      throw new Error('not allowed')
    },
  })
  assert.equal(await copyText('tmux attach'), 'failed')
  assert.equal(thrown.at(-1), 'remove')
})
