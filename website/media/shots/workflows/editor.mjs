// The editor with a small Workflow, as a tree of its Steps.
export default {
  page: '/workflows',
  size: { width: 1180, height: 1000 },
  actions: [
    { click: { selector: '[role=tab]', text: 'Workflows', exact: true } },
    { click: { selector: 'button[aria-label="Edit plan-first"]' } },
  ],
  ready: ['Settings and Grants', 'Valid'],
}
