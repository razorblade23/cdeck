// PROTOTYPE, throwaway. Three looks for cdeck, switchable via `?variant=`, on the real screens.
// `?data=sample` (the default) shows made-up data; `?data=live` reads the running backend.
// Nothing is ever written: every request that would change something is refused.
import './base.css'
import './variants.css'
import { sampleResponse } from './sample'

export const VARIANTS = [
  { key: 'A', name: 'Midnight Violet' },
  { key: 'B', name: 'Neon Terminal' },
  { key: 'C', name: 'Warm Pop' },
  { key: '0', name: 'Today (unstyled)' },
]

/** Kept in sessionStorage too, as moving between the app's paths drops the address's query. */
function setting(name: string, fallback: string): string {
  const key = `prototype-${name}`
  const value =
    new URLSearchParams(location.search).get(name) ?? sessionStorage.getItem(key) ?? fallback
  sessionStorage.setItem(key, value)
  return value
}

export function installPrototype() {
  let variant = setting('variant', 'A')
  const data = setting('data', 'sample')
  document.documentElement.dataset.variant = variant

  const realFetch = window.fetch.bind(window)
  window.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.origin)
    if (!url.pathname.startsWith('/api/')) return realFetch(input, init)
    const method = init?.method ?? 'GET'
    if (data === 'sample') {
      const body = sampleResponse(method, url.pathname.slice(4), url.searchParams)
      if (body !== undefined) return Response.json(body)
    } else if (method === 'GET') return realFetch(input, init)
    return Response.json(
      { message: 'Prototype: nothing is changed or saved here.' },
      { status: 409 },
    )
  }

  // No Terminal connects, so that nothing can be typed into a real Session.
  const RealWebSocket = window.WebSocket
  window.WebSocket = class extends RealWebSocket {
    constructor(url: string | URL, protocols?: string | string[]) {
      super(String(url).includes('/ws/') ? 'ws://127.0.0.1:1/' : url, protocols)
    }
  }

  const bar = document.createElement('div')
  bar.id = 'prototype-switcher'
  const button = (label: string, name: string, onClick: () => void) => {
    const element = document.createElement('button')
    element.textContent = label
    element.setAttribute('aria-label', name)
    element.onclick = onClick
    return element
  }
  const title = document.createElement('span')
  const show = () => {
    const found = VARIANTS.find((v) => v.key === variant) ?? VARIANTS[0]
    title.textContent = `${found.key} · ${found.name}`
    document.documentElement.dataset.variant = found.key
  }
  const address = (name: string, value: string) => {
    sessionStorage.setItem(`prototype-${name}`, value)
    const url = new URL(location.href)
    url.searchParams.set(name, value)
    history.replaceState(history.state, '', url)
  }
  const cycle = (step: number) => {
    const index = VARIANTS.findIndex((v) => v.key === variant)
    variant = VARIANTS[(index + step + VARIANTS.length) % VARIANTS.length].key
    address('variant', variant)
    show()
  }
  bar.append(
    button('←', 'Previous look', () => cycle(-1)),
    title,
    button('→', 'Next look', () => cycle(1)),
    button(`data: ${data}`, 'Switch data', () => {
      address('data', data === 'sample' ? 'live' : 'sample')
      location.reload()
    }),
  )
  show()
  document.body.append(bar)
  window.addEventListener('keydown', (event) => {
    const target = event.target as HTMLElement
    if (target.closest('input, textarea, select, [contenteditable], .xterm')) return
    if (event.key === 'ArrowLeft') cycle(-1)
    if (event.key === 'ArrowRight') cycle(1)
  })
}
