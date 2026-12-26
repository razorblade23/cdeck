import { SORT } from '../../samples/sessions.mjs'

// A question of the Agent's, to answer from a phone.
export default {
  sample: 'sessions',
  viewport: 'phone',
  page: (sample) => `/tasks/${sample.tasks[SORT]}/terminal`,
  ready: ['Alphabetical'],
}
