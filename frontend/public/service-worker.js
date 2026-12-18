// cdeck's service worker, which shows the Notifications that arrive by web push, with or without
// a cdeck page open, and follows the one you tap back to cdeck. It caches nothing and intercepts
// no requests, so it has no `fetch` handler: there is no offline use.

// A new version takes over at once, rather than after every cdeck page has been closed.
self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('push', (event) => {
  event.waitUntil(receive(readMessage(event.data)))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  event.waitUntil(follow(event.notification.data ?? {}))
})

/** What cdeck sent, as `{ kind, ... }`, or null if it can't be read. */
function readMessage(data) {
  try {
    return data?.json() ?? null
  } catch {
    return null
  }
}

/** What the title of a Session's Notification calls each state it can be about. */
const SESSION_STATE_LABELS = { needs_input: 'Needs input', ready: 'Ready' }

/**
 * Shows what a push brought, but for a Session's while you are looking at cdeck here. One that
 * you come to look at only as it is being shown is closed again. A "settled" message, sent once
 * what a Notification asked has been done, only closes it and shows nothing (browsers may limit
 * such silent pushes).
 */
function receive(message) {
  if (message?.kind === 'run' && message.event === 'settled') {
    return closeNotifications(`run-${message.run_id}`)
  }
  if (message?.kind === 'session' && message.state === 'settled') {
    return inTurn(() => closeNotifications(`task-${message.task_id}`))
  }
  if (message?.kind === 'session' && Object.hasOwn(SESSION_STATE_LABELS, message.state)) {
    return inTurn(() => showSession(message))
  }
  if (message?.kind === 'run' && Object.hasOwn(RUN_EVENT_LABELS, message.event)) {
    return showRun(message)
  }
  if (message?.kind === 'test') {
    // Shown even with a cdeck window focused, so that the check tells something.
    return show('Test Notification', { body: 'Notifications from cdeck reach this browser.' })
  }
  // From a newer cdeck than this worker knows.
  return show('cdeck', { body: 'Open cdeck to see what is new.' })
}

/** What the title of a Run's Notification calls each event it can be about. */
const RUN_EVENT_LABELS = {
  notify: null,
  failed: 'Run failed',
  cancelled: 'Run cancelled',
  gate: 'Waiting for you',
  asking: 'Has questions',
  time_limit: 'Near its time limit',
}

/**
 * Shows a Run's Notification, in place of one the Run already has. Unlike a Session's it is shown
 * while you look at cdeck, as a Notify step's message is only to be read here.
 */
async function showRun({ event, run_id, task_title, project_name, text, title, body }) {
  const tag = `run-${run_id}`
  await closeNotifications(tag)
  const label = RUN_EVENT_LABELS[event]
  // The words come ready from cdeck; a message without them is from one that predates that.
  const [shownTitle, shownBody] = wordedBy(title, body) ?? [
    label ? `${label} · ${task_title}` : task_title,
    [text, project_name].filter(Boolean).join('\n'),
  ]
  await show(shownTitle, {
    body: shownBody,
    tag,
    renotify: true,
    // Near the time limit, tapping it lands on the step's +15 min and +30 min.
    data: { runId: run_id, focus: event === 'time_limit' ? 'time-limit' : undefined },
  })
}

/** The title and body cdeck worded, if it sent both as text, and otherwise null. */
function wordedBy(title, body) {
  return typeof title === 'string' && typeof body === 'string' ? [title, body] : null
}

function show(title, options) {
  return self.registration.showNotification(title, { icon: '/icon-192.png', ...options })
}

// Settles once the latest action given to inTurn() has.
let latest = Promise.resolve()

/**
 * Runs the action after those before it, so that of two pushes about one Task handled together,
 * the later finds the earlier's Notification to replace.
 */
function inTurn(action) {
  const done = latest.then(action)
  latest = done.catch(() => {})
  return done
}

/**
 * Shows a Session's Notification, in place of any the Task already has, unless a cdeck window is
 * being looked at. Then it is dropped for good.
 */
async function showSession({ state, task_id, task_title, project_name, title, body }) {
  if (await isLookingAtCdeck()) return
  const tag = `task-${task_id}`
  // Closed first, so that the new one gets attention in browsers without `renotify`.
  await closeNotifications(tag)
  const [shownTitle, shownBody] = wordedBy(title, body) ?? [
    `${SESSION_STATE_LABELS[state]} · ${task_title}`,
    project_name,
  ]
  await show(shownTitle, {
    body: shownBody,
    tag,
    renotify: true,
    data: { taskId: task_id },
  })
  // A page that came to be looked at meanwhile may have cleared before there was this to clear.
  if (await isLookingAtCdeck()) await closeNotifications(tag)
}

/** Failing is let pass: showing matters more, and one of the same tag replaces them anyway. */
async function closeNotifications(tag) {
  try {
    const shown = await self.registration.getNotifications({ tag })
    shown.forEach((notification) => notification.close())
  } catch {
    // They stay.
  }
}

// The paths of this origin at which the backend serves something other than the app: its API and
// the pages that describe it. See backend/src/cdeck/main.py.
const NOT_THE_APP = /^\/(api(\/.*)?|docs(\/oauth2-redirect)?|redoc|openapi\.json)$/

/** cdeck's windows in this browser, those not controlled by this worker included. */
async function cdeckWindows() {
  const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
  return windows.filter((client) => !NOT_THE_APP.test(new URL(client.url).pathname))
}

/** Whether a cdeck window is both visible and focused. If that can't be told, none is. */
async function isLookingAtCdeck() {
  try {
    const windows = await cdeckWindows()
    return windows.some((client) => client.visibilityState === 'visible' && client.focused)
  } catch {
    return false
  }
}

/**
 * Brings a cdeck window forward, or opens one. With a Task's id it goes to that Task's Terminal,
 * with a Run's id to that Run's page: an open window is asked to go there itself, which, unlike
 * navigating it from here, does not reload it. Browsers allow focusing and opening only shortly
 * after the tap.
 */
async function follow({ taskId, runId, focus }) {
  const windows = await cdeckWindows()
  const target =
    windows.find((client) => client.focused) ??
    windows.find((client) => client.visibilityState === 'visible') ??
    windows[0]
  if (!target) {
    let path = '/'
    if (runId !== undefined) path = `/runs/${runId}${focus === 'time-limit' ? '#time-limit' : ''}`
    else if (taskId !== undefined) path = `/tasks/${taskId}/terminal`
    await self.clients.openWindow(path)
    return
  }
  // The page listens for this: see src/webPush/shownNotifications.ts.
  if (runId !== undefined) target.postMessage({ type: 'open-run', runId, focus })
  else if (taskId !== undefined) target.postMessage({ type: 'open-terminal', taskId })
  await target.focus()
}
