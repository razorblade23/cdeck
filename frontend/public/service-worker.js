// cdeck's service worker, which shows the Notifications that arrive by web push, with or without
// a cdeck page open. It caches nothing and intercepts no requests, so it has no `fetch` handler:
// there is no offline use.

// A new version takes over at once, rather than after every cdeck page has been closed.
self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('push', (event) => {
  event.waitUntil(show(readMessage(event.data)))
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

/** Every push must end in something shown: browsers allow no silent ones. */
function show(message) {
  const options = { icon: '/icon-192.png' }
  if (message?.kind === 'test') {
    // Shown even with a cdeck window focused, so that the check tells something.
    return self.registration.showNotification('Test Notification', {
      ...options,
      body: 'Notifications from cdeck reach this browser.',
    })
  }
  if (message?.kind === 'session' && Object.hasOwn(SESSION_STATE_LABELS, message.state)) {
    return self.registration.showNotification(
      `${SESSION_STATE_LABELS[message.state]} · ${message.task_title}`,
      { ...options, body: message.project_name },
    )
  }
  // From a newer cdeck than this worker knows.
  return self.registration.showNotification('cdeck', {
    ...options,
    body: 'Open cdeck to see what is new.',
  })
}
