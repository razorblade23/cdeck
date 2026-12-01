import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url))
const manifest = JSON.parse(read('public/manifest.webmanifest').toString())
const pageBackground = /--bg:\s*(#[0-9a-f]{6});/.exec(read('src/index.css').toString())?.[1]

/** What a PNG's header says of it. Colour type 2 is RGB, without transparency, and 6 is RGBA. */
function pngHeader(file: string) {
  const png = read(`public${file}`)
  return { size: `${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`, colourType: png[25] }
}

test('colours the installed app and the browser as the page background', () => {
  assert.equal(pageBackground, '#0e1020')
  assert.equal(manifest.background_color, pageBackground)
  assert.equal(manifest.theme_color, pageBackground)
  assert.match(
    read('index.html').toString(),
    new RegExp(`<meta name="theme-color" content="${pageBackground}" />`),
  )
})

test('lists the icons under their names, the one for Notifications included', () => {
  assert.deepEqual(
    manifest.icons.map((icon: { src: string; purpose?: string }) => [icon.src, icon.purpose]),
    [
      ['/icon-192.png', undefined],
      ['/icon-512.png', undefined],
      ['/icon-maskable-512.png', 'maskable'],
    ],
  )
})

test('has every icon at its stated size', () => {
  for (const { src, sizes } of manifest.icons) {
    assert.equal(pngHeader(src).size, sizes, src)
  }
})

test('has a maskable icon without transparency, and the others with it', () => {
  assert.equal(pngHeader('/icon-maskable-512.png').colourType, 2)
  assert.equal(pngHeader('/icon-192.png').colourType, 6)
  assert.equal(pngHeader('/icon-512.png').colourType, 6)
})
