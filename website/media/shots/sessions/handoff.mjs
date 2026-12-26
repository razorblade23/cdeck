import { COOK } from '../../samples/sessions.mjs'

// What cdeck wrote down when the Session was stopped, beside Resume.
export default {
  sample: 'parallel',
  page: '/board',
  size: { width: 1440, height: 1100 },
  actions: [{ wait: COOK }, { click: COOK }],
  ready: ['Handoff note', 'Resume'],
  clip: '.task-panel',
}
