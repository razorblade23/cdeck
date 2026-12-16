/** A part of an error message: a sentence to read or a block of YAML to copy. */
export type ProblemPart = { kind: 'text'; text: string } | { kind: 'code'; text: string }

/**
 * An error of a Workflow file or a failed Step, split where it holds indented lines, which are the
 * YAML to write in its place. The sentences keep their line breaks; the YAML loses the indent that
 * set it apart, so that what is copied can be pasted into the file.
 */
export function problemParts(message: string): ProblemPart[] {
  const parts: ProblemPart[] = []
  let code: string[] = []
  let text: string[] = []
  const endText = () => {
    if (text.length > 0) parts.push({ kind: 'text', text: text.join('\n') })
    text = []
  }
  const endCode = () => {
    while (code.length > 0 && code[code.length - 1].trim() === '') code.pop()
    if (code.length > 0) {
      const indent = Math.min(
        ...code.filter((line) => line.trim() !== '').map((line) => line.length - line.trimStart().length),
      )
      parts.push({ kind: 'code', text: code.map((line) => line.slice(indent)).join('\n') })
    }
    code = []
  }
  for (const line of message.split('\n')) {
    if (/^ {2,}\S/.test(line)) {
      endText()
      code.push(line)
    } else if (code.length > 0 && line.trim() === '') {
      code.push(line)
    } else {
      endCode()
      text.push(line)
    }
  }
  endCode()
  endText()
  return parts
}
