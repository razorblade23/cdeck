import { SUGGEST } from '../../samples/sessions.mjs'

// Sessions that wait on you, above a Run to review, which is open.
export default {
  sample: 'sessions',
  page: '/',
  size: { width: 1180, height: 790 },
  actions: [{ wait: 'Needs input' }, { click: SUGGEST }],
  ready: ['Needs you', 'Completed', 'Details'],
}
