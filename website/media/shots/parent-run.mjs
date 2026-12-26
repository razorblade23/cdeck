import { PARENT } from '../seed.mjs'

export default {
  page: (sample) => `/runs/${sample.runs[PARENT]}`,
  size: { height: 1190 },
  ready: ['At a Join', 'Rename and archive lists'],
  clip: '.run-page',
}
