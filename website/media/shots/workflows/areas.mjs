import { GATE } from '../../seed.mjs'

export default {
  page: (sample) => `/runs/${sample.runs[GATE]}`,
  // The Run page's button leads to the Project's settings.
  actions: [{ click: { selector: 'button', text: 'Tracks', exact: true } }],
  ready: ['Add an Area'],
  clip: '.panel:has(#project-areas) .row-list',
}
