import { ISSUE } from '../../samples/intake.mjs'

// Intake unfolded at the head of the Board.
export default {
  sample: 'intake',
  page: '/board',
  size: { width: 1180, height: 640 },
  actions: [{ click: { selector: '.intake-toggle' } }],
  ready: [ISSUE, 'Made by an Agent'],
}
