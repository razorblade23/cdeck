import { REVIEWED } from '../../samples/steps.mjs'

export default {
  sample: 'steps',
  page: (sample) => `/runs/${sample.runs[REVIEWED]}`,
  size: { height: 992 },
  // The latest Pass is open already.
  actions: [{ wait: 'the Repeat ended in Pass 2' }, { pause: 100 }, { click: { selector: 'summary', text: 'Pass 1 of 2' } }],
  ready: [{ selector: 'button', text: 'Merge', exact: true }, { selector: '.run-pass[open] summary', text: 'Pass 1 of 2' }, 'the Repeat ended in Pass 2'],
  clip: '.run-page',
}
