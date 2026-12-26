export default {
  sample: 'first-start',
  page: '/',
  size: { width: 1000, height: 590 },
  actions: [
    { click: { selector: 'input[placeholder="/home/me/code/my-repo"]' } },
    { type: '/home/you/code/pantry' },
    { click: { selector: '#project-basics input, input[required]' } },
    { type: 'Pantry' },
  ],
  ready: ['Create your first Project'],
}
