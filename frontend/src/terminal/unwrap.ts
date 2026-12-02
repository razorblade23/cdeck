/** A Terminal screen's lines, a line to a row (xterm.js's wrapped rows joined), and its width. */
export type ScreenText = { lines: string[]; columns: number }

export const EMPTY_SCREEN_TEXT: ScreenText = { lines: [], columns: 0 }

/** How far short of the full width a line may fall and still count as full: the word that did not fit. */
const SLACK = 12
/** Columns the Agent's TUI keeps free at the end of a line: a word ending there still wraps. */
const MARGIN = 2

const INDENT = /^ */
// A line that is only rules, box-drawing or other separator characters.
const SEPARATOR = /^[\s\-_=~*#─-╿]+$/
// A bullet, a numbered item, a quote or a box edge begins a new line of its own.
const MARKER = /^(?:[-*+•◦▪>│┃|#$]\s|\d+[.)]\s|[─-╿])/

const firstWord = (line: string) => line.trimStart().split(/\s/, 1)[0]
const indentOf = (line: string) => INDENT.exec(line)![0].length

/** The lines as drawn: blanks at the end of each line, and blank lines at the end, left out. */
export function drawnText(lines: string[]): string {
  return lines
    .map((line) => line.trimEnd())
    .join('\n')
    .trimEnd()
}

/**
 * The lines with those the Agent's TUI broke itself joined back into one, a single space where each
 * break was. xterm.js does not mark such rows as wrapped, so it is a guess: a line runs on into the
 * next only if it reached close to the full `columns`, is not blank or a separator, and the next is
 * not blank, no less indented, and not the start of a list item or other marker. A line that fills
 * `columns` exactly was split inside a word, and is joined with no space.
 */
export function unwrap(lines: string[], columns: number): string {
  const rows = lines.map((line) => line.trimEnd())
  if (columns <= 0) return drawnText(rows)
  const out: string[] = []
  let last = '' // the row last added, as drawn
  for (const row of rows) {
    const runsOn =
      out.length > 0 &&
      last.trim() !== '' &&
      !SEPARATOR.test(last) &&
      // A longer line is one xterm.js joined; where it ended on the last row is not known.
      last.length <= columns &&
      last.length >= columns - SLACK &&
      row.trim() !== '' &&
      // The first word of the next row would not have fitted on this one.
      last.length + 1 + firstWord(row).length > columns - MARGIN &&
      indentOf(row) >= indentOf(last) &&
      !MARKER.test(row.trimStart())
    if (runsOn) {
      const split = last.length >= columns
      out[out.length - 1] += (split ? '' : ' ') + row.trimStart()
    } else out.push(row)
    last = row
  }
  return out.join('\n').trimEnd()
}
