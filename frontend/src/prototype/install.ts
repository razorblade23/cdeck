// PROTOTYPE, throwaway (#212). Three ways to Dispatch a Workflow and watch its Run, switchable via
// `?variant=`, on the real board. All data is made up: no request reaches the backend.
import { useSyncExternalStore } from 'react'
import './run.css'
import { sampleResponse } from './sample'
import { openRun, requestPanel, useStore } from './store'

const VARIANTS = [
  { key: 'A', name: 'In the Task panel' },
  { key: 'B', name: 'A Run page' },
  { key: 'C', name: 'Timeline drawer' },
]

function initial(): string {
  const value =
    new URLSearchParams(location.search).get('variant') ??
    sessionStorage.getItem('prototype-variant')
  return VARIANTS.some((v) => v.key === value) ? value! : 'A'
}

let variant = initial()
const listeners = new Set<() => void>()
export function useVariant() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => variant,
  )
}

let latest: ReturnType<typeof useStore> | undefined
/** Keeps the switcher's "follow Notification" button pointed at the present Runs. */
export function useTrackRuns() {
  latest = useStore()
}

export function installPrototype() {
  const realFetch = window.fetch.bind(window)
  window.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.origin)
    if (!url.pathname.startsWith('/api/')) return realFetch(input, init)
    const body = sampleResponse(init?.method ?? 'GET', url.pathname.slice(4), url.searchParams)
    if (body !== undefined) return Response.json(body)
    return Response.json(
      { message: 'Prototype: nothing is changed or saved here.' },
      { status: 409 },
    )
  }
  // No event stream either.
  window.EventSource = class extends EventTarget {
    static CLOSED = 2
    readyState = 0
    close() {}
  } as unknown as typeof EventSource

  document.documentElement.dataset.variant = variant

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
    title.textContent = `${variant} · ${VARIANTS.find((v) => v.key === variant)!.name}`
    document.documentElement.dataset.variant = variant
  }
  const cycle = (step: number) => {
    const index = VARIANTS.findIndex((v) => v.key === variant)
    variant = VARIANTS[(index + step + VARIANTS.length) % VARIANTS.length].key
    sessionStorage.setItem('prototype-variant', variant)
    const url = new URL(location.href)
    url.searchParams.set('variant', variant)
    history.replaceState(history.state, '', url)
    show()
    listeners.forEach((listener) => listener())
  }
  bar.append(
    button('←', 'Previous variant', () => cycle(-1)),
    title,
    button('→', 'Next variant', () => cycle(1)),
    button('🔔 Gate', 'Follow the Gate Notification', () => {
      const run = latest?.runs.find((r) => r.state === 'gate')
      if (!run) return window.alert('No Run is At a Gate. Reload to reset the data.')
      if (variant === 'A') requestPanel(run.projectId, run.taskId)
      else openRun(run, 'check-brief')
    }),
  )
  show()
  document.body.append(bar)
  window.addEventListener('keydown', (event) => {
    const target = event.target as HTMLElement
    if (target.closest('input, textarea, select, [contenteditable]')) return
    if (event.key === 'ArrowLeft') cycle(-1)
    if (event.key === 'ArrowRight') cycle(1)
  })
}
