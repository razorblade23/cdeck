import { GATE } from '../../seed.mjs'

export default {
  page: (sample) => `/runs/${sample.runs[GATE]}`,
  size: { height: 900 },
  ready: ['At a Gate', 'Your Answer is final'],
  clip: '.run-page',
}
