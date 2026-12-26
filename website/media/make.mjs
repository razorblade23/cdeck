// Makes the stills and videos declared in shots/ (run by make.sh, inside scripts/preview.sh).
import { execFileSync } from 'node:child_process'
import { mkdirSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

import { launch } from './browser.mjs'
import { endRuns } from './seed.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const assets = join(here, '../src/assets')
const root = process.env.MEDIA_ROOT
const url = process.env.URL
// preview.sh's own directory: its database, and the data and configuration beside it.
const data = process.env.XDG_DATA_HOME
const database = data && join(dirname(data), 'cdeck.db')

const SIZES = { desktop: { width: 1440, height: 900 }, phone: { width: 390, height: 844, mobile: true } }
const MAX_BYTES = 1_000_000
const SECONDS = [5, 15]

// What the app is filled with. A shot names another than Pantry's own with `sample`: each is made in a
// cdeck of its own, so that none changes what the others show.
const MAIN = 'pantry'
const sampleOf = (shot) => shot.sample ?? MAIN
const loadSample = (name) => import(name === MAIN ? './seed.mjs' : `./samples/${name}.mjs`)

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms))

// Every file below shots/ is one shot, named by its path.
async function shots(only) {
  const files = readdirSync(join(here, 'shots'), { recursive: true })
    .filter((file) => file.endsWith('.mjs'))
    .sort()
  const wanted = files
    .map((file) => ({ file, name: file.slice(0, -4) }))
    .filter(({ name }) => !only || name === only || name.startsWith(only.replace(/\/?$/, '/')))
  if (!wanted.length)
    throw new Error(`No shot is named ${only}. There are: ${files.map((f) => f.slice(0, -4)).join(', ')}.`)
  return Promise.all(
    wanted.map(async ({ file, name }) => ({
      name,
      ...(await import(pathToFileURL(join(here, 'shots', file)))).default,
    })),
  )
}

// In the page: the throwaway directories read as a home would, and a video gets a pointer.
function prepare(paths, pointer) {
  const rename = (text) => paths.reduce((out, [from, to]) => out.split(from).join(to), text)
  const walk = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = rename(node.nodeValue)
      if (text !== node.nodeValue) node.nodeValue = text
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      for (const name of ['value', 'title', 'placeholder'])
        if (typeof node[name] === 'string' && rename(node[name]) !== node[name]) node[name] = rename(node[name])
      node.childNodes.forEach(walk)
    }
  }
  const start = () => {
    new MutationObserver(() => walk(document.body)).observe(document, {
      subtree: true,
      childList: true,
      characterData: true,
    })
    setInterval(() => walk(document.body), 100)
    const style = document.createElement('style')
    style.textContent = `*{caret-color:transparent}
      .media-pointer{position:fixed;z-index:2147483647;pointer-events:none;left:-40px;top:-40px}
      .media-press{position:fixed;z-index:2147483646;pointer-events:none;width:44px;height:44px;margin:-22px;
        border-radius:50%;background:#a78bfa88;border:2px solid #c4b5fd;animation:media-press .5s ease-out forwards}
      @keyframes media-press{from{transform:scale(.3);opacity:1}to{transform:scale(1.2);opacity:0}}`
    document.head.append(style)
    if (!pointer) return
    const arrow = document.createElement('div')
    arrow.className = 'media-pointer'
    arrow.innerHTML =
      '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2l16 11h-7l4 7-3 2-4-8-6 5z" fill="#fff" stroke="#000" stroke-width="1.5"/></svg>'
    // In the top layer, so that it shows over a dialog too.
    arrow.popover = 'manual'
    arrow.style.cssText = 'margin:0;border:0;padding:0;background:none;overflow:visible;right:auto;bottom:auto'
    document.documentElement.append(arrow)
    const raise = () => {
      if (arrow.matches(':popover-open')) arrow.hidePopover()
      arrow.showPopover()
    }
    addEventListener('mousemove', (e) => {
      raise()
      arrow.style.left = `${e.clientX - 4}px`
      arrow.style.top = `${e.clientY - 2}px`
    }, true)
    addEventListener('mousedown', (e) => {
      const press = document.createElement('div')
      press.className = 'media-press'
      press.style.left = `${e.clientX}px`
      press.style.top = `${e.clientY}px`
      ;(document.querySelector('dialog[open]') ?? document.body).append(press)
      setTimeout(() => press.remove(), 600)
    }, true)
  }
  if (document.body) start()
  else addEventListener('DOMContentLoaded', start)
}

// The smallest visible element that matches, as `{x, y, width, height}`, or null.
function find(target, scroll) {
  const { selector, text, exact } = typeof target === 'string' ? { selector: target } : target
  const found = [...document.querySelectorAll(selector ?? 'body *')].filter((element) => {
    const box = element.getBoundingClientRect()
    if (!box.width || !box.height || element.checkVisibility?.({ visibilityProperty: true }) === false) return false
    if (!text) return true
    const own = element.textContent.trim().replace(/\s+/g, ' ')
    return exact ? own === text : own.includes(text)
  })
  // The deepest of those that hold the text.
  const element = text ? found.find((e) => !found.some((other) => other !== e && e.contains(other))) : found[0]
  if (!element) return null
  if (scroll) element.scrollIntoView({ block: 'center', behavior: 'instant' })
  const box = element.getBoundingClientRect()
  return { x: box.x, y: box.y, width: box.width, height: box.height }
}

function targetOf(spec) {
  return spec.selector || spec.text ? spec : { text: spec }
}

async function waitFor(page, target, scroll = false, seconds = 15) {
  const end = Date.now() + seconds * 1000
  for (;;) {
    const box = await page.evaluate(find, target, scroll)
    if (box) return box
    if (Date.now() > end) throw new Error(`Nothing on the page matches ${JSON.stringify(target)}.`)
    await sleep(100)
  }
}

// What the page showed when a shot failed, for its writer. Git ignores the folder.
async function onFailure(page, name, work) {
  try {
    await work()
  } catch (error) {
    const file = join(here, '../../.impeccable/shots', `failed-${name.replaceAll('/', '-')}.png`)
    const { data: image } = await page.send('Page.captureScreenshot')
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, Buffer.from(image, 'base64'))
    throw new Error(`${error.message} The page is in ${relative(join(here, '../..'), file)}`)
  }
}

// Chromium drops a press that arrives while it takes a picture, so the two take turns.
let turn = Promise.resolve()
const inTurn = (work) => (turn = turn.catch(() => {}).then(work))

// One thing a shot does, on the page or in front of the camera.
async function act(page, action, camera) {
  const pause = (ms) => (camera ? sleep(ms) : sleep(Math.min(ms, 100)))
  if (action.wait) await waitFor(page, targetOf(action.wait))
  else if (action.pause) await pause(action.pause)
  else if (action.scroll) await waitFor(page, targetOf(action.scroll), true)
  else if (action.click) {
    const box = await waitFor(page, targetOf(action.click))
    const to = { x: box.x + box.width / 2, y: box.y + box.height / 2 }
    const from = camera?.pointer ?? to
    const steps = camera ? 18 : 1
    for (let i = 1; i <= steps; i++) {
      const at = (1 - Math.cos((Math.PI * i) / steps)) / 2
      await page.send('Input.dispatchMouseEvent', {
        type: 'mouseMoved',
        x: from.x + (to.x - from.x) * at,
        y: from.y + (to.y - from.y) * at,
      })
      if (camera) await sleep(30)
    }
    if (camera) camera.pointer = to
    await pause(250)
    await inTurn(async () => {
      for (const type of ['mousePressed', 'mouseReleased'])
        await page.send('Input.dispatchMouseEvent', { type, ...to, button: 'left', clickCount: 1 })
    })
    await pause(350)
  } else if (action.type) {
    for (const character of action.type) {
      await page.send('Input.insertText', { text: character })
      await pause(45)
    }
  } else if (action.replay) replay(action.replay)
  else if (action.still) camera?.still()
  else throw new Error(`Unknown action ${JSON.stringify(action)}.`)
}

// Puts a recorded Session somewhere else in its recording. Only for a sample with Sessions.
const replay = (wanted) => filler.replay(root, sample.tasks, wanted)

const sizeOf = (shot) => ({ ...SIZES[shot.viewport ?? 'desktop'], ...shot.size })

const viewport = (page, size, scale) =>
  page.send('Emulation.setDeviceMetricsOverride', {
    width: size.width,
    height: size.height,
    deviceScaleFactor: scale,
    mobile: Boolean(size.mobile),
  })

async function open(browser, shot, sample, { scale, pointer }) {
  const size = sizeOf(shot)
  for (const wanted of [shot.replay ?? []].flat()) replay(wanted)
  const page = await browser.page()
  await viewport(page, size, scale)
  if (size.mobile) await page.send('Emulation.setTouchEmulationEnabled', { enabled: true })
  await page.send('Emulation.setScrollbarsHidden', { hidden: true })
  await page.send('Emulation.setTimezoneOverride', { timezoneId: 'UTC' })
  await page.send('Page.enable')
  await page.send('Emulation.setFocusEmulationEnabled', { enabled: true })
  const paths = [
    [join(root, 'home'), '~'],
    [data, '~/.local/share'],
  ]
  await page.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `(${prepare})(${JSON.stringify(paths)}, ${pointer})`,
  })
  const path = typeof shot.page === 'function' ? shot.page(sample) : shot.page
  if (/undefined/.test(path)) throw new Error(`The sample has no page ${path}.`)
  await page.send('Page.navigate', { url: url + path })
  return page
}

const settle = async (page) => {
  await page.evaluate(() => document.fonts.ready.then(() => true))
  await sleep(600)
}

async function still(browser, shot, sample) {
  const page = await open(browser, shot, sample, { scale: 2, pointer: false })
  await onFailure(page, shot.name, async () => {
    for (const action of shot.actions ?? []) await act(page, action)
    for (const text of shot.ready) await waitFor(page, targetOf(text))
  })
  // The pointer leaves what it pressed, so that nothing is shown as hovered.
  if (shot.actions) await page.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 0, y: 0 })
  await settle(page)
  let box = shot.clip && (await waitFor(page, shot.clip))
  // An element that ends below the view gets a taller view, not a picture cut off.
  if (box && box.y + box.height > sizeOf(shot).height) {
    await viewport(page, { ...sizeOf(shot), height: Math.ceil(box.y + box.height) + 16 }, 2)
    await settle(page)
    box = await waitFor(page, shot.clip)
  }
  const { data: image } = await page.send('Page.captureScreenshot', {
    ...(box && { clip: { ...box, scale: 1 } }),
  })
  save(`${shot.name}.png`, Buffer.from(image, 'base64'))
  if (filler.replay) terminalSizes()
  await page.close()
}

// The size each open Terminal has in a shot: what to record a Session at, to fill it (record.mjs).
function terminalSizes() {
  const format = '#{?session_attached,    #{session_name}: #{window_width} x #{window_height},}'
  const found = execFileSync('tmux', ['list-windows', '-a', '-F', format], { encoding: 'utf8' })
  for (const line of found.split('\n').filter(Boolean)) console.log(line)
}

async function video(browser, shot, sample) {
  const page = await open(browser, shot, sample, { scale: shot.scale ?? 1.5, pointer: true })
  // Presses reach only the page in front.
  await page.send('Page.bringToFront')
  for (const text of shot.ready) await waitFor(page, targetOf(text))
  await settle(page)
  const frames = []
  const directory = join(root, 'frames', shot.name)
  mkdirSync(directory, { recursive: true })
  let recording = true
  let wanted
  const camera = {
    pointer: { x: 60, y: 60 },
    still: () => (wanted = true),
  }
  const start = Date.now()
  const record = (async () => {
    while (recording) {
      const at = (Date.now() - start) / 1000
      const keep = wanted
      const { data: image } = await inTurn(() => page.send('Page.captureScreenshot', { optimizeForSpeed: true }))
      const file = join(directory, `${String(frames.length).padStart(5, '0')}.png`)
      writeFileSync(file, Buffer.from(image, 'base64'))
      if (keep) {
        save(`${shot.name}.png`, Buffer.from(image, 'base64'))
        wanted = false
      }
      frames.push({ file, at })
      await sleep(20)
    }
  })()
  await page.send('Input.dispatchMouseEvent', { type: 'mouseMoved', ...camera.pointer })
  try {
    await onFailure(page, shot.name, async () => {
      for (const action of shot.actions) await act(page, action, camera)
    })
  } finally {
    recording = false
    await record
  }
  await page.close()
  if (!shot.actions.some((a) => a.still)) throw new Error(`${shot.name} has no {still: true} action.`)

  const end = (Date.now() - start) / 1000
  const list = frames.map((f, i) => `file '${f.file}'\nduration ${((frames[i + 1]?.at ?? end) - f.at).toFixed(3)}`)
  list.push(`file '${frames.at(-1).file}'`)
  writeFileSync(join(directory, 'frames.txt'), list.join('\n'))
  const output = join(assets, `${shot.name}.mp4`)
  execFileSync(
    process.env.MEDIA_FFMPEG,
    ['-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', join(directory, 'frames.txt'),
      '-vf', 'fps=20,scale=trunc(iw/2)*2:trunc(ih/2)*2:out_color_matrix=bt709:out_range=tv,format=yuv420p',
      '-c:v', 'libx264', '-preset', 'slow', '-crf', '26', '-colorspace', 'bt709', '-color_primaries', 'bt709',
      '-color_trc', 'bt709', '-movflags', '+faststart', '-an', output],
    { timeout: 60000 },
  )
  const seconds = Number(
    execFileSync(process.env.MEDIA_FFPROBE, ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', output]),
  )
  const bytes = statSync(output).size
  const wrong =
    (bytes > MAX_BYTES && `is ${bytes} bytes, over the cap of ${MAX_BYTES}`) ||
    ((seconds < SECONDS[0] || seconds > SECONDS[1]) && `lasts ${seconds.toFixed(1)} s, not ${SECONDS.join(' to ')}`)
  if (wrong) {
    rmSync(output)
    throw new Error(`${shot.name}.mp4 ${wrong}.`)
  }
  console.log(`  ${relative(join(here, '../..'), output)}  ${seconds.toFixed(1)} s, ${Math.round(bytes / 1000)} kB`)
}

function save(name, bytes) {
  const file = join(assets, name)
  mkdirSync(dirname(file), { recursive: true })
  writeFileSync(file, bytes)
  console.log(`  ${relative(join(here, '../..'), file)}  ${Math.round(bytes.length / 1000)} kB`)
}

const started = Date.now()
let all = await shots(process.env.ONLY)
if (process.argv.includes('--samples')) {
  console.log([...new Set(all.map(sampleOf))].join('\n'))
  process.exit()
}
all = all.filter((shot) => sampleOf(shot) === process.env.MEDIA_SAMPLE)
const filler = await loadSample(process.env.MEDIA_SAMPLE)
let browser
let sample
const finish = async () => {
  browser?.close()
  await endRuns({ url, database }).catch((error) => console.error(error.message))
}
for (const signal of ['SIGINT', 'SIGTERM'])
  process.once(signal, () => finish().finally(() => process.exit(130)))
// Whatever hangs, the command ends.
setTimeout(() => {
  console.error('site-media: gave up after 5 minutes.')
  finish().finally(() => process.exit(1))
}, 300_000).unref()

try {
  sample = await filler.seed({ url, root, configHome: process.env.XDG_CONFIG_HOME, database })
  console.log(`Seeded ${process.env.MEDIA_SAMPLE} in ${Math.round((Date.now() - started) / 1000)} s.`)
  browser = await launch(process.env.MEDIA_CHROME, join(root, 'chromium'))
  const failures = []
  const attempt = (shot, make) =>
    make(browser, shot, sample).catch((error) => failures.push(`${shot.name}: ${error.message}`))
  // Stills side by side, but for those of replayed Sessions, which share a Terminal's size and place.
  // Videos after them and one at a time, as they press things.
  const stills = all.filter((s) => !s.video)
  if (filler.replay) for (const shot of stills) await attempt(shot, still)
  else await Promise.all(stills.map((shot) => attempt(shot, still)))
  for (const shot of all.filter((s) => s.video)) await attempt(shot, video)
  if (failures.length) throw new Error(failures.join('\n'))
  console.log(`Done in ${Math.round((Date.now() - started) / 1000)} s.`)
} catch (error) {
  console.error(`site-media: ${error.message}`)
  process.exitCode = 1
} finally {
  await finish()
  process.exit(process.exitCode ?? 0)
}
