import { branchesOf, type Branch, type StepList, type TreeStep } from './stepTree.ts'

/** A piece of a branch's heading: text, or a value of the file shown as code. */
export type HeadingPart = { text: string; code: boolean }

const text = (t: string): HeadingPart => ({ text: t, code: false })
const code = (t: string): HeadingPart => ({ text: t, code: true })

/**
 * What a branch of a Condition tests, as a sentence: "`brief.outcome` is `done`", "The value is
 * `done`" while the Condition's value is not set, and "Otherwise" for its `otherwise`.
 */
export function branchHeading(value: string | null, branch: Branch): HeadingPart[] {
  if (branch.otherwise) return [text('Otherwise')]
  return value ? [code(value), text(' is '), code(branch.name)] : [text('The value is '), code(branch.name)]
}

/**
 * What a Repeat's body is, as a sentence: "Repeat until `review.verdict` is `clean`, at most 2
 * times". What is not set yet is said as such.
 */
export function repeatHeading(step: Extract<TreeStep, { kind: 'repeat' }>): HeadingPart[] {
  const { value } = step.until
  const values = step.until.in.filter(Boolean)
  const until: HeadingPart[] = value ? [code(value)] : [text('a value')]
  if (values.length === 1) until.push(text(' is '), code(values[0]))
  else if (values.length > 1) {
    until.push(text(' is one of '))
    values.forEach((v, i) => until.push(...(i > 0 ? [text(', ')] : []), code(v)))
  }
  const times = step.max === '1' ? 'at most 1 time' : step.max ? `at most ${step.max} times` : 'with no limit set'
  return [text('Repeat until '), ...until, text(`, ${times}`)]
}

/** How many Steps a list holds, those in the branches of its Conditions too. */
export function stepCount(list: StepList): number {
  return list.steps.reduce(
    (count, step) =>
      count + 1 + branchesOf(step).reduce((n, b) => n + stepCount(b), 0),
    0,
  )
}

/** A folded branch's count: "No Steps", "1 Step", "3 Steps". */
export function stepCountText(list: StepList): string {
  const count = stepCount(list)
  return count === 0 ? 'No Steps' : count === 1 ? '1 Step' : `${count} Steps`
}
