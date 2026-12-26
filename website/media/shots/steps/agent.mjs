// An Agent step at work: its time against its limit, its log and the box to steer it. The page is
// low and scrolled to its end, so that the picture is wide and has the Step under the Run's name.
export default {
  page: (sample) => `/runs/${sample.runs['Sync ticked items between phones']}`,
  size: { height: 715 },
  ready: ['Running now', 'Steer this step', 'Sending each tick as it happens.'],
  actions: [{ scroll: '2000 characters' }, { wait: '+15 min' }, { scroll: '2000 characters' }],
  clip: '.run-page',
}
