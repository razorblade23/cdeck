// The third stage's build Step: the Verify command failed once, and passed after a Verify round.
const build = '.run-timeline > li:nth-child(3)'

export default {
  sample: 'tutorial',
  page: (sample) => `/runs/${sample.runs.build}`,
  size: { height: 1065 },
  actions: [
    // Evidence and Merge arrive late and move what is below them.
    { wait: { selector: 'button', text: 'Merge', exact: true } },
    { pause: 100 },
    { pause: 100 },
    { click: { selector: `${build} > details > summary` } },
    { pause: 100 },
    { click: { selector: '.run-verify > summary' } },
  ],
  ready: ['Completed', 'FAILED (failures=1)'],
  clip: '.run-page',
}
