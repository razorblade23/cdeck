/**
 * Where a Step may be moved to, in any list or branch, and what the move would break. No dragging:
 * the Step panel offers these places, and a move is one change to the text.
 *
 * The places are those Add Step offers: any list, any index from the first place to the one after
 * the last. A Step stays out of its own branches, and where it already stands.
 */
import { parseDocument } from 'yaml'
import { type Reshaped } from './stepOps.ts'
import { fitsInBody } from './repeatEdits.ts'
import { branchesOf, type Path, readStepTree, samePath, stepAt, type StepList, type TreeStep } from './stepTree.ts'
import { commentsIn, type Edit, editYaml, whyNotEditable } from './yamlEdit.ts'

/** Which Steps read which, as the workflow check gives them, by Step id. */
export type StepReads = { reads: Record<string, string[]> }

/** Where a Step may go: the list of Steps, and the index in it the Step would stand at. */
export type MovePosition = {
  list: Path
  index: number
  /** The Condition or Repeat and the branch the list is, or null for the Steps at the top. */
  within: { condition: string; branch: string; otherwise: boolean; repeat?: true } | null
  /** Whether the list is in a Repeat's body, a Condition's branch there included. */
  inRepeat: boolean
  /** The Steps either side of the place, by id. */
  after: string | null
  before: string | null
  /** What the move would break, or null where it breaks nothing. */
  warning: string | null
}

type Place = Omit<MovePosition, 'warning'>

function placesIn(
  list: StepList,
  within: Place['within'],
  skip: TreeStep,
  inRepeat = false,
): Place[] {
  const places: Place[] = Array.from({ length: list.steps.length + 1 }, (_, index) => ({
    list: list.path,
    index,
    within,
    inRepeat,
    after: list.steps[index - 1]?.id ?? null,
    before: list.steps[index]?.id ?? null,
  }))
  const inside = list.steps.flatMap((step) =>
    step === skip
      ? []
      : branchesOf(step).flatMap((branch) =>
          placesIn(
            branch,
            {
              condition: step.id,
              branch: branch.name,
              otherwise: branch.otherwise,
              ...(step.kind === 'repeat' && { repeat: true as const }),
            },
            skip,
            inRepeat || step.kind === 'repeat',
          ),
        ),
  )
  return [...places, ...inside]
}

/** Every place the Step at `path` may take, in the order the lists stand in the file. */
function places(tree: StepList, step: TreeStep): Place[] {
  const own = step.path
  const here = own.slice(0, -1)
  const index = own.at(-1) as number
  return placesIn(tree, null, step).filter(
    (place) =>
      !(samePath(place.list, here) && (place.index === index || place.index === index + 1)) &&
      // A Repeat's body holds only some kinds of Step, and no other Repeat.
      (!place.inRepeat || fitsInBody(step)),
  )
}

/** For each Step, the ids of the Steps certain to have run before it (as the check works it out). */
function certainBefore(list: StepList, known: Set<string>, out: Map<string, Set<string>>) {
  const seen = new Set(known)
  for (const step of list.steps) {
    out.set(step.id, new Set(seen))
    branchesOf(step).forEach((branch) => certainBefore(branch, seen, out))
    seen.add(step.id)
  }
}

/** The readings that fail in the tree, as `reader\0read`, with what to say of each. */
function broken(tree: StepList, reads: StepReads['reads']): Map<string, string> {
  const before = new Map<string, Set<string>>()
  certainBefore(tree, new Set(), before)
  // `before` is filled in the order the Steps stand in the file.
  const order = [...before.keys()]
  const found = new Map<string, string>()
  for (const [reader, read] of Object.entries(reads)) {
    const known = before.get(reader)
    if (!known) continue
    for (const other of read) {
      if (known.has(other) || !before.has(other)) continue
      found.set(
        `${reader}\0${other}`,
        order.indexOf(other) < order.indexOf(reader)
          ? `${reader} reads ${other}, which is made in a branch that may not run before it.`
          : `${reader} reads ${other}, which would run after it.`,
      )
    }
  }
  return found
}

/** The places the Step at `path` may be moved to, each with a warning where a reference breaks. */
export function movePositions(text: string, path: Path, reading?: StepReads): MovePosition[] {
  const { tree } = readStepTree(text)
  const step = tree && stepAt(tree, path)
  if (!tree || !step) return []
  const reads = reading?.reads ?? {}
  const already = broken(tree, reads)
  return places(tree, step).map((place) => {
    const moved = moveStepTo(text, path, place.list, place.index)
    const after = moved.text === null ? null : readStepTree(moved.text).tree
    const warnings = after
      ? [...broken(after, reads)].filter(([key]) => !already.has(key)).map(([, said]) => said)
      : []
    return { ...place, warning: warnings.length ? warnings.join(' ') : null }
  })
}

/** `path` as it stands once a Step is put into `list` at `index`. */
function afterInsert(path: Path, list: Path, index: number): Path {
  const at = list.length
  if (path.length > at && samePath(path.slice(0, at), list) && (path[at] as number) >= index) {
    return [...path.slice(0, at), (path[at] as number) + 1, ...path.slice(at + 1)]
  }
  return path
}

/** `path` as it stands once the Step at `gone` is taken out of its list. */
function afterRemove(path: Path, gone: Path): Path {
  const at = gone.length - 1
  if (path.length > at && samePath(path.slice(0, at), gone.slice(0, at))) {
    if ((path[at] as number) > (gone[at] as number)) {
      return [...path.slice(0, at), (path[at] as number) - 1, ...path.slice(at + 1)]
    }
  }
  return path
}

const YAML_VIEW = 'edit it in the YAML view.'

/**
 * Why a Step can't be carried to another list as it is written, or null. Moving between lists
 * writes the Step anew, so what that would lose is refused: comments on it or above it, and a Step
 * written in flow style `{ ... }`.
 */
function whyNotCarried(text: string, step: TreeStep): string | null {
  const [start, end] = step.range
  if (text[start] === '{') {
    return `${step.id} is written on one line, which a move between lists would change, so ${YAML_VIEW}`
  }
  let from = text.lastIndexOf('\n', start - 1) + 1
  // Comment lines right above the Step are about it.
  while (from > 0) {
    const above = text.lastIndexOf('\n', from - 2) + 1
    if (!text.slice(above, from - 1).trim().startsWith('#')) break
    from = above
  }
  const to = text.indexOf('\n', end) < 0 ? text.length : text.indexOf('\n', end)
  return commentsIn(text, from, to).length > 0
    ? `${step.id} has a comment that a move between lists would lose, so ${YAML_VIEW}`
    : null
}

/**
 * The Step at `path` put into the list at `list`, at `index` (counted before the Step leaves its
 * place). Within one list it is moved as Move up and Move down move it. Where the text can't be
 * changed whole, nothing is.
 */
export function moveStepTo(text: string, path: Path, list: Path, index: number): Reshaped {
  const reading = readStepTree(text)
  if (!reading.tree) return { text: null, open: null, reason: reading.reason }
  const step = stepAt(reading.tree, path)
  if (!step) return { text: null, open: null, reason: 'There is no such Step.' }
  const target = places(reading.tree, step).find(
    (place) => samePath(place.list, list) && place.index === index,
  )
  if (!target) return { text: null, open: null, reason: 'The Step can not go there.' }

  const here = path.slice(0, -1)
  const from = path.at(-1) as number
  let edits: Edit[]
  let open: Path
  if (samePath(list, here)) {
    // Every Step between the two places is passed over once.
    const to = index > from ? index - 1 : index
    const by = to > from ? 1 : -1
    edits = Array.from({ length: Math.abs(to - from) }, (_, n) => ({
      op: 'move' as const,
      path: [...here, from + by * n],
      by,
    }))
    open = [...here, to]
  } else {
    const refused = whyNotEditable(text, path) ?? whyNotCarried(text, step)
    if (refused) return { text: null, open: null, reason: refused }
    const document = parseDocument(text, { schema: 'core' })
    const node = document.getIn(path, true) as { toJS(doc: unknown): unknown }
    const value = node.toJS(document)
    edits = [
      { op: 'insert', path: list, index, value: value as never, block: true },
      { op: 'remove', path: afterInsert(path, list, index) },
    ]
    open = afterRemove([...list, index], afterInsert(path, list, index))
  }
  const result = editYaml(text, ...edits)
  return result.text === null
    ? { text: null, open: null, reason: result.reason }
    : { text: result.text, open, reason: null }
}
