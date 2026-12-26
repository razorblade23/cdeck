import { UNITS } from '../../samples/sessions.mjs'

// Claude Code asks before it runs a script it has no permission for.
export default {
  sample: 'sessions',
  page: (sample) => `/tasks/${sample.tasks[UNITS]}/terminal`,
  size: { width: 1120, height: 668 },
  ready: [UNITS, 'Needs input', 'Do you want to proceed?'],
}
