import { GATE } from '../../seed.mjs'

export default {
  page: (sample) => `/runs/${sample.runs[GATE]}`,
  // The Run page's button leads to the Tracks in the Project's settings.
  actions: [{ click: { selector: 'button', text: 'Tracks', exact: true } }],
  ready: ['split-and-build'],
  // `sync`, the fourth. All six together are taller than a page should show.
  clip: '.track-rules > li:nth-child(4)',
}
