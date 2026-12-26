import { STOCK } from '../../samples/sessions.mjs'

// Three Sessions of one Project at once, each on a Child Task in its own Worktree.
export default {
  sample: 'parallel',
  page: '/board',
  size: { height: 760 },
  ready: [STOCK, 'Working'],
}
