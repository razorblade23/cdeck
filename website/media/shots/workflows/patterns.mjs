// What Add Step offers below the kinds of Step.
export default {
  page: '/workflows',
  size: { width: 760, height: 3600 },
  actions: [
    { click: { selector: '[role=tab]', text: 'Workflows', exact: true } },
    { click: { selector: 'button[aria-label="Edit quick-fix"]' } },
    { wait: 'Valid' },
    { click: { selector: 'button', text: 'Add Step', exact: true } },
  ],
  ready: ['Ask me first', 'Merge when clean'],
  clip: 'section[aria-label="Patterns"]',
}
