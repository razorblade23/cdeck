import { SUGGEST } from '../../samples/sessions.mjs'

// The plan of a real Agent, in the Run that carried it out.
export default {
  sample: 'sessions',
  page: (sample) => `/runs/${sample.runs[SUGGEST]}`,
  size: { height: 1040 },
  actions: [{ wait: 'Total cost' }, { click: { selector: 'summary', text: 'Details' } }, { click: { selector: 'summary', text: 'Result' } }],
  ready: ['Completed'],
  clip: '.run-page',
}
