/**
 * Whether this browser is enabled for Notifications, and enabling, testing and disabling it.
 *
 * The browser remembers that the user enabled it, until they disable it or it loses the
 * permission. cdeck knows it by its push subscription, which is registered again on each load, and
 * made anew if it is gone or cdeck's key has changed.
 */

import { useSyncExternalStore } from 'react'
import { ApiError, apiDelete, apiGet, apiPost, apiPut } from '../api/client'
import type { components } from '../api/schema'

type PublicKeyRead = components['schemas']['PublicKeyRead']
type PushAddress = components['schemas']['PushAddress']

const ENABLED_KEY = 'cdeck.notificationsEnabled'
const WORKER_URL = '/service-worker.js'
// Held by whichever page of this browser is changing its subscription.
const LOCK = 'cdeck.notifications'

const REFUSED =
  'Notifications are blocked for this site. Allow them in the browser’s settings for this site, ' +
  'then try again.'

/** A failure with a message meant for the user. */
class Problem extends Error {}

/** Why this browser can't be enabled as things are, or null if it can be tried. */
function unavailableReason(): string | null {
  if (!window.isSecureContext) {
    return (
      'Notifications need a secure connection: open cdeck at localhost on its own machine, or ' +
      'over HTTPS, such as through tailscale serve.'
    )
  }
  const supported =
    'serviceWorker' in navigator &&
    'locks' in navigator &&
    'PushManager' in window &&
    'Notification' in window
  if (!supported) {
    return 'This browser, or this kind of window such as a private one, does not support web push.'
  }
  if (Notification.permission === 'denied') return REFUSED
  return null
}

interface State {
  enabled: boolean
  /** Why the browser can't be enabled as things are. */
  unavailable: string | null
  /** The browser should be enabled but has no subscription, as making one failed. */
  lapsed: boolean
  pending: boolean
  /** Why the latest action failed. */
  problem: string | null
  testSent: boolean
}

// Set when making a subscription fails, until one is made or found, or another page changes what
// is stored.
let lapsed = false

const wanted = () => localStorage.getItem(ENABLED_KEY) !== null

/** What follows from the browser as it is now. */
function look(): Pick<State, 'enabled' | 'unavailable' | 'lapsed'> {
  const unavailable = unavailableReason()
  const should = unavailable === null && wanted() && Notification.permission === 'granted'
  return { enabled: should && !lapsed, unavailable, lapsed: should && lapsed }
}

let state: State = { ...look(), pending: false, problem: null, testSent: false }
const listeners = new Set<() => void>()

function update(changes: Partial<State> = {}) {
  state = { ...state, ...changes, ...look() }
  listeners.forEach((listener) => listener())
}

/** Looks again at what may have changed outside this page. */
function refresh() {
  turnOffWithoutPermission()
  update()
  if (state.lapsed) void findSubscription()
}

/** Losing the permission turns Notifications off for good: only the user turns them on again. */
function turnOffWithoutPermission() {
  if (!('Notification' in window) || !wanted() || Notification.permission === 'granted') return
  localStorage.removeItem(ENABLED_KEY)
  lapsed = false
  inTurn(async () => {
    if (!wanted()) await discardExisting() // unless enabled again meanwhile
  })
}

/** Another page may have made the subscription that this one could not. */
async function findSubscription() {
  if (!(await existingSubscription())) return
  lapsed = false
  update()
}

function onStorage(event: StorageEvent) {
  // A null key stands for all of the storage having been cleared.
  if (event.key === ENABLED_KEY || event.key === null) lapsed = false
  refresh()
}

// For as long as the page lives, whether or not the controls are shown: other pages may enable or
// disable the browser, and its settings may change the permission.
window.addEventListener('storage', onStorage)
window.addEventListener('focus', refresh)
// Where the browser can't tell of a change of permission, the next focus finds it.
navigator.permissions
  ?.query({ name: 'notifications' })
  .then((permission) => permission.addEventListener('change', refresh))
  .catch(() => {})

function subscribe(onChange: () => void) {
  listeners.add(onChange)
  refresh()
  return () => {
    listeners.delete(onChange)
  }
}

// The same object until something in it differs, as useSyncExternalStore needs.
let snapshot = state
function getSnapshot(): State {
  const keys = Object.keys(state) as (keyof State)[]
  if (keys.some((key) => snapshot[key] !== state[key])) snapshot = state
  return snapshot
}

export const useWebPush = () => useSyncExternalStore(subscribe, getSnapshot)

let underWay = 0

/**
 * Runs the action once `ready`, while no other page or action of this browser changes the
 * subscription, so that none undoes another halfway.
 */
function inTurn(action: () => Promise<void>, ready: Promise<unknown> = Promise.resolve()) {
  underWay++
  update({ pending: true, problem: null, testSent: false })
  void ready
    .then(() => navigator.locks.request(LOCK, action))
    .catch((error: unknown) => update({ problem: describe(error) }))
    .finally(() => {
      underWay--
      update({ pending: underWay > 0 })
    })
}

function describe(error: unknown): string {
  if (error instanceof Problem || error instanceof ApiError) return error.message
  return `That did not work: ${error instanceof Error ? error.message : String(error)}`
}

/** The answer of a request to cdeck. */
async function fromCdeck<T>(request: Promise<T>): Promise<T> {
  try {
    return await request
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new Problem('cdeck could not be reached.')
  }
}

/** Enables this browser. Call it from the user's tap, as browsers require for the permission. */
export function enable() {
  if (unavailableReason() !== null) return
  // Asked here and now: after waiting for anything, the tap would no longer count.
  const asked = Notification.requestPermission()
  // The lock is taken only once answered, so that an open question holds no other page up.
  inTurn(async () => {
    const permission = await asked
    if (permission === 'denied') throw new Problem(REFUSED)
    if (permission !== 'granted') {
      throw new Problem('Notifications were not allowed. Try again, and allow them when asked.')
    }
    await register(await currentSubscription())
    // A new value each time, so that other pages are told even if one was stored.
    localStorage.setItem(ENABLED_KEY, new Date().toISOString())
  }, asked)
}

export function disable() {
  inTurn(async () => {
    localStorage.removeItem(ENABLED_KEY)
    lapsed = false
    await discardExisting()
  })
}

export function sendTest() {
  inTurn(async () => {
    if (!look().enabled) return
    const subscription = await renew()
    if (!subscription) return
    const address: PushAddress = { endpoint: subscription.endpoint }
    try {
      await fromCdeck(apiPost<void>('/web-push/test', address))
    } catch (error) {
      if (!(error instanceof ApiError && error.reason === 'push_subscription_gone')) throw error
      // cdeck has forgotten it, and it is of no more use here either.
      localStorage.removeItem(ENABLED_KEY)
      await subscription.unsubscribe()
      throw new Problem(`${error.message} Enable Notifications again.`)
    }
    update({ testSent: true })
  })
}

/** On load: has cdeck know an enabled browser's subscription as it is now. */
export function renewSubscription() {
  turnOffWithoutPermission()
  if (!look().enabled) return
  inTurn(async () => {
    if (look().enabled) await renew()
  })
}

/**
 * Has cdeck know the enabled browser's present subscription, which is returned. Null if the
 * browser stopped being enabled meanwhile, as by losing the permission, in which case the
 * subscription is discarded.
 */
async function renew(): Promise<PushSubscription | null> {
  const subscription = await currentSubscription()
  await register(subscription)
  if (wanted() && Notification.permission === 'granted') return subscription
  await discard(subscription)
  return null
}

const register = (subscription: PushSubscription) =>
  fromCdeck(apiPut<void>('/web-push/subscriptions', subscription.toJSON()))

/** This browser's subscription for cdeck's present key, made now if there is none. */
async function currentSubscription(): Promise<PushSubscription> {
  const registration = await serviceWorker()
  const { public_key } = await fromCdeck(apiGet<PublicKeyRead>('/web-push/public-key'))
  const key = fromBase64Url(public_key)
  let subscription = await registration.pushManager.getSubscription()
  if (subscription && !isSameKey(subscription.options.applicationServerKey, key)) {
    await discard(subscription)
    subscription = null
  }
  if (!subscription) {
    try {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
      })
    } catch (error) {
      lapsed = true
      if (error instanceof Error && error.name === 'NotAllowedError') throw new Problem(REFUSED)
      throw new Problem(
        'The browser could not subscribe at its push service' +
          `${error instanceof Error ? ` (${error.message})` : ''}. Check that it can reach the ` +
          'internet. In Brave on the desktop, switch on “Use Google services for push ' +
          'messaging” in brave://settings/privacy, then try again.',
      )
    }
  }
  lapsed = false
  return subscription
}

async function serviceWorker(): Promise<ServiceWorkerRegistration> {
  try {
    await navigator.serviceWorker.register(WORKER_URL)
  } catch (error) {
    throw new Problem(
      'This browser could not set up Notifications here' +
        `${error instanceof Error ? ` (${error.message})` : ''}.`,
    )
  }
  return navigator.serviceWorker.ready
}

async function existingSubscription() {
  const registration = await navigator.serviceWorker.getRegistration()
  return (await registration?.pushManager.getSubscription()) ?? null
}

async function discardExisting() {
  const subscription = await existingSubscription()
  if (subscription) await discard(subscription)
}

/** Ends a subscription, and has cdeck forget it. */
async function discard(subscription: PushSubscription) {
  const address: PushAddress = { endpoint: subscription.endpoint }
  // Should cdeck miss this, the push service tells it at the next send that it is gone.
  await apiDelete('/web-push/subscriptions', address).catch(() => {})
  await subscription.unsubscribe()
}

function fromBase64Url(text: string) {
  const binary = atob(text.replaceAll('-', '+').replaceAll('_', '/'))
  return Uint8Array.from(binary, (character) => character.charCodeAt(0))
}

function isSameKey(used: ArrayBuffer | null, key: Uint8Array): boolean {
  if (used === null) return false
  const bytes = new Uint8Array(used)
  return bytes.length === key.length && bytes.every((byte, i) => byte === key[i])
}
