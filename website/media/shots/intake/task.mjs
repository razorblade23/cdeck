import { ISSUE } from '../../samples/intake.mjs'

// The Issue that is first in Intake, opened.
export default {
  sample: 'intake',
  page: '/board',
  size: { width: 1180, height: 620 },
  actions: [{ click: { selector: '.intake-toggle' } }, { click: ISSUE }],
  ready: ['Take on begins', 'Turn down'],
}
