// The fifth stage's Run, reviewed clean at once and ready to merge.
export default {
  sample: 'tutorial',
  page: (sample) => `/runs/${sample.runs.tell}`,
  size: { height: 900 },
  ready: ['Completed', { selector: 'button', text: 'Merge', exact: true }],
  clip: '.run-page',
}
