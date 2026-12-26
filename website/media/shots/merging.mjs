// The Merge dialog of a Project with no GitHub repo: a Local merge.
export default {
  sample: 'tutorial',
  page: (sample) => `/runs/${sample.runs.tell}`,
  size: { width: 1100, height: 640 },
  actions: [{ click: { selector: 'button', text: 'Merge', exact: true } }],
  ready: ["Merge this Task's branch?", { selector: 'dialog button', text: 'Merge', exact: true }],
}
