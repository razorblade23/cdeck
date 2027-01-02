// A throwaway cdeck of this worktree, held open for one test. `scripts/preview.sh` starts it, seeds
// its sample data and deletes all of it, so its head says what a test finds there.
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const preview = fileURLToPath(new URL('../../scripts/preview.sh', import.meta.url))

// What preview.sh runs for us: its shell, reading one command per line until we close its input.
// The input also closes when the test's process dies, so a cdeck is never left behind.
const shell = `
printf 'cdeck-ready %s\\n' "$URL"
while IFS= read -r line; do
  eval "$(printf %s "$line" | base64 -d)" </dev/null
  printf '\\ncdeck-done %s\\n' "$?"
done
`

export type Cdeck = {
  /** Its address; the API is under `${url}/api`. */
  url: string
  /**
   * Runs commands in preview.sh's shell, with its variables and functions, and returns what they
   * print: `sh('echo "$OVERRULE"')`, `sh('live_session')`, `sh('reply Done.')`.
   */
  sh(commands: string): Promise<string>
  log(): Promise<string>
  stop(): Promise<void>
}

export async function startCdeck(): Promise<Cdeck> {
  // In a process group of its own: a Ctrl+C must not cut short the deleting of its data.
  const child = spawn('sh', [preview, shell], { detached: true })
  let out = ''
  let errors = ''
  let ended = false
  let wake = () => {}
  child.stdout.on('data', (data) => {
    out += data
    wake()
  })
  child.stderr.on('data', (data) => (errors += data))
  const closed = new Promise<void>((resolve) =>
    child.on('close', () => {
      ended = true
      wake()
      resolve()
    }),
  )

  async function read(marker: RegExp) {
    for (;;) {
      const found = marker.exec(out)
      if (found) {
        const before = out.slice(0, found.index)
        out = out.slice(found.index + found[0].length)
        return { before, value: found[1] }
      }
      if (ended) throw new Error(`The throwaway cdeck ended.\n${errors}`)
      await new Promise<void>((resolve) => (wake = resolve))
    }
  }

  async function sh(commands: string) {
    child.stdin.write(`${Buffer.from(commands).toString('base64')}\n`)
    const { before, value } = await read(/\ncdeck-done (\d+)\n/)
    if (value !== '0') throw new Error(`${commands} ended with ${value}.\n${before}\n${errors}`)
    return before.trimEnd()
  }

  async function stop() {
    child.stdin.end()
    const stuck = setTimeout(() => process.kill(-child.pid!, 'SIGKILL'), 20_000)
    await closed
    clearTimeout(stuck)
  }

  try {
    const { value: url } = await read(/cdeck-ready (\S+)\n/)
    // The configuration directory is directly in the throwaway directory, as its log is.
    return { url, sh, log: () => sh('cat "${XDG_CONFIG_HOME%/config}/log"'), stop }
  } catch (error) {
    await stop()
    throw error
  }
}
