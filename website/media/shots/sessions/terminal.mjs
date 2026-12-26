import { COOK } from '../../samples/sessions.mjs'

// The Session that has finished its Task: what it changed, the tests and its last words.
export default {
  sample: 'sessions',
  page: (sample) => `/tasks/${sample.tasks[COOK]}/terminal`,
  size: { width: 1120, height: 668 },
  ready: [COOK, 'Ready', 'committed as'],
}
