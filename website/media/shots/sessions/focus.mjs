import { COOK } from '../../samples/sessions.mjs'

export default {
  sample: 'one-session',
  page: '/focus',
  size: { width: 1120, height: 860 },
  ready: [COOK, 'Working', 'esc to interrupt'],
}
