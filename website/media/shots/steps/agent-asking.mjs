// A Run whose Agent has a question, with its recommended answer.
export default {
  page: (sample) => `/runs/${sample.runs['Merge changes made offline']}`,
  size: { height: 900 },
  ready: ['Asking', 'Go with recommended'],
  clip: '.run-dock[data-kind="asking"]',
}
