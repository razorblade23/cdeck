// The Card of a triaged Task with its Assessment open. "docs" is a Track of one Card only.
const CARD = 'Write the help page for households'

export default {
  page: '/board',
  size: { height: 1300 },
  // The Runs' lines arrive late and would move the button.
  actions: [
    { wait: '7 Child Runs' },
    { wait: 'Last Run: Completed' },
    { pause: 100 },
    { click: { selector: 'button[aria-label="Track: docs"]' } },
  ],
  ready: ['Save Assessment'],
  clip: { selector: '.card', text: CARD },
}
