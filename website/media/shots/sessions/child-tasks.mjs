import { PRINT } from '../../samples/sessions.mjs'

// One Session works through three Child Tasks and finishes each itself. Three times as fast
// as it went.
export default {
  sample: 'sessions',
  video: true,
  replay: { task: PRINT, to: 12.5 },
  page: (sample) => `/tasks/${sample.tasks[PRINT]}/terminal`,
  size: { width: 1120, height: 668 },
  ready: [PRINT, 'esc to interrupt'],
  actions: [
    { pause: 500 },
    { replay: { task: PRINT, from: 12.5, to: 'end', speed: 3 } },
    { wait: 'cdeck task finish T-9' },
    { pause: 300 },
    { click: { selector: '[aria-label="Back to board"]' } },
    { click: { selector: '.card-title, button, a', text: PRINT } },
    { wait: '2/3 done' },
    { pause: 300 },
    { still: true },
    { wait: '3/3 done' },
    { pause: 1800 },
  ],
}
