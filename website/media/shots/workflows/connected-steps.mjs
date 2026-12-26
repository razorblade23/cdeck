// The editor with `build` open: the Step it reads is marked.
export default {
  page: '/workflows',
  size: { width: 1180, height: 1000 },
  actions: [
    { click: { selector: '[role=tab]', text: 'Workflows', exact: true } },
    { click: { selector: 'button[aria-label="Edit plan-build-review"]' } },
    { wait: 'Valid' },
    { scroll: { selector: '.step-card-id', text: 'build', exact: true } },
    { click: { selector: '.step-card-id', text: 'build', exact: true } },
    { wait: 'Used by' },
    { scroll: { selector: '.step-fact', text: 'Answers: build, stop' } },
  ],
  ready: ['Read by the open Step', 'Used by'],
}
