// The first stage's Run, its plan opened: Details, then Result.
export default {
  sample: 'tutorial',
  page: (sample) => `/runs/${sample.runs.plan}`,
  size: { height: 490 },
  actions: [
    { wait: 'Details' },
    { click: { selector: 'summary', text: 'Details', exact: true } },
    { pause: 100 },
    { click: { selector: 'summary', text: 'Result', exact: true } },
  ],
  ready: ['Completed', 'In server/times.py'],
  clip: '.run-page',
}
