import { GATE } from '../seed.mjs'

export default {
  page: '/',
  // Below 1200 px the Desk has no third pane, which would be empty here.
  size: { width: 1180, height: 880 },
  actions: [{ click: GATE }],
  ready: ['Needs you', 'Your Answer is final'],
}
