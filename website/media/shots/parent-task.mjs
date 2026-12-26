import { PARENT } from '../seed.mjs'

export default {
  page: '/board',
  size: { height: 1300 },
  actions: [{ wait: PARENT }, { click: PARENT }, { click: 'Show 2 done' }],
  ready: ['Child Tasks', 'Store lists per household'],
  clip: '.task-panel',
}
