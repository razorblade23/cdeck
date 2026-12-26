import { GATE } from '../../seed.mjs'

// Answering the Gate with a note: open it from the Desk, type the note, press build, and the Run
// goes on. It changes the Run, so it is a video: they are made after every still.
export default {
  video: true,
  page: '/',
  size: { width: 1100, height: 740 },
  // The list as it will stay: a card that arrives late would move the one about to be pressed.
  ready: [GATE, 'Merge changes made offline', 'Rename and archive lists', '7 Child Runs'],
  actions: [
    { pause: 700 },
    { click: GATE },
    { wait: 'Your Answer is final' },
    { pause: 500 },
    { still: true },
    { pause: 900 },
    { click: { selector: 'textarea' } },
    { type: 'Round eggs to whole ones.' },
    { pause: 700 },
    { click: { selector: 'button', text: 'build', exact: true } },
    { wait: 'Running now' },
    { pause: 3000 },
  ],
}
