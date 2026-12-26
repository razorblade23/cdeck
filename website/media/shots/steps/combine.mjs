import { COMBINED } from '../../samples/steps.mjs'

export default {
  sample: 'steps',
  page: (sample) => `/runs/${sample.runs[COMBINED]}`,
  size: { height: 1172 },
  ready: ['together', 'Print the plan'],
  clip: '.run-page',
}
