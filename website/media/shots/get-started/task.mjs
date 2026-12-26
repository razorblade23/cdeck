import { FIRST } from '../../samples/first-project.mjs'

export default {
  sample: 'first-project',
  page: '/board',
  size: { width: 1180, height: 540 },
  actions: [
    { click: { selector: 'button[aria-label="Add task to Next"]' } },
    { type: FIRST.title },
    { click: { selector: 'textarea' } },
    { type: FIRST.body },
  ],
  ready: ['Next', { selector: 'button', text: 'Add', exact: true }],
}
