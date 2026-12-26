// The first Card whose Run can be begun: Sort the shopping list by aisle.
export default {
  page: '/board',
  size: { height: 1100 },
  // The Run lines arrive late and move the Cards.
  actions: [
    { wait: '7 Child Runs' },
    { wait: 'Run Next (3)' },
    { pause: 100 },
    { click: { selector: 'button[aria-label="Run"]:not(:disabled)' } },
  ],
  ready: ['Text you approve', 'Sort the shopping list by aisle'],
  clip: 'dialog[open]',
}
