// Just enough of the Chrome DevTools Protocol, over Node's own WebSocket.
import { spawn } from 'node:child_process'

const limit = (promise, seconds, what) => {
  let timer
  return Promise.race([
    promise,
    new Promise((_, fail) => (timer = setTimeout(() => fail(new Error(`Timed out: ${what}.`)), seconds * 1000))),
  ]).finally(() => clearTimeout(timer))
}

export async function launch(program, profile) {
  const chrome = spawn(
    program,
    ['--headless', '--no-sandbox', '--remote-debugging-port=0', '--lang=en-US', '--font-render-hinting=none',
      // The same page gives the same pixels.
      '--disable-gpu', '--disable-partial-raster', '--disable-skia-runtime-opts', '--disable-lcd-antialiasing',
      `--user-data-dir=${profile}`, 'about:blank'],
    { detached: true, stdio: ['ignore', 'ignore', 'pipe'] },
  )
  const close = () => {
    try {
      process.kill(-chrome.pid, 'SIGKILL')
    } catch {}
  }
  process.on('exit', close)
  const address = await limit(
    new Promise((ok, fail) => {
      chrome.on('error', fail)
      chrome.on('exit', (code) => fail(new Error(`Chromium ended with ${code}.`)))
      chrome.stderr.on('data', (data) => {
        const found = String(data).match(/ws:\/\/\S+/)
        if (found) ok(found[0])
      })
    }),
    20,
    'Chromium to start',
  ).catch((error) => {
    close()
    throw error
  })

  const socket = new WebSocket(address)
  await limit(new Promise((ok) => (socket.onopen = ok)), 10, 'the connection to Chromium')
  let count = 0
  const waiting = new Map()
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data)
    waiting.get(message.id)?.(message)
    waiting.delete(message.id)
  }
  const send = (method, params = {}, sessionId) =>
    limit(
      new Promise((ok, fail) => {
        waiting.set(++count, (m) => (m.error ? fail(new Error(`${method}: ${m.error.message}`)) : ok(m.result)))
        socket.send(JSON.stringify({ id: count, method, params, sessionId }))
      }),
      20,
      method,
    )

  // A page with storage of its own, so that shots can't see what another one pressed.
  const page = async () => {
    const { browserContextId } = await send('Target.createBrowserContext')
    const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId })
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
    return {
      send: (method, params) => send(method, params, sessionId),
      close: () => send('Target.disposeBrowserContext', { browserContextId }),
      async evaluate(fn, ...args) {
        const { result, exceptionDetails } = await send(
          'Runtime.evaluate',
          { expression: `(${fn})(...${JSON.stringify(args)})`, returnByValue: true, awaitPromise: true },
          sessionId,
        )
        if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text)
        return result.value
      },
    }
  }
  return { page, close }
}
