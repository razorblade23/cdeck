import { STOCK, STOCK_PARTS } from '../../samples/sessions.mjs'

// What Run children shows before it begins: the Child Tasks in order, and the Workflow for them.
export default {
  sample: 'run-children',
  page: '/board',
  size: { height: 1000 },
  actions: [{ wait: STOCK }, { click: STOCK }, { click: { selector: 'button', text: 'Run children' } }],
  ready: ['To carry out, in this order', STOCK_PARTS[2], 'Builds on'],
  clip: 'dialog[open]',
}
