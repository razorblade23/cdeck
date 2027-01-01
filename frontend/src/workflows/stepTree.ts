/**
 * A Workflow file's text read as its tree of Steps. The text stays the source of truth: the tree
 * only says what is there and where, so that each Step can be found in it again.
 *
 * What a tree can't show is left to the YAML view, with the reason. A Step that is merely not
 * filled in yet is shown with what it has; whether the file is valid is the server's to say.
 */
import {
  type Document,
  isAlias,
  isMap,
  isScalar,
  isSeq,
  LineCounter,
  type Node,
  parseDocument,
  Scalar,
  visit,
  type YAMLMap,
  type YAMLSeq,
} from 'yaml'

/** A mapping's key as the document holds it, or a place in a list. */
export type PathKey = string | number | boolean | null

/**
 * Where something stands, as `Document.getIn` takes it. Where an alias is on the way, the path
 * goes through what it repeats, which `getIn` does not follow.
 */
export type Path = PathKey[]

/** Offsets into the text read: `[start, end]`. */
export type SourceRange = [number, number]

export type StepList = { path: Path; steps: TreeStep[] }

/** One case of a Condition, or its `otherwise`. */
export type Branch = StepList & { name: string; otherwise: boolean }

/** One `{value, in}` of a Repeat's `until`. */
export type Clause = { value: string | null; in: string[] }

export type StepContent =
  | {
      kind: 'agent'
      skill: string | null
      changesFiles: boolean
      grants: string[]
      /** The `run` of each of the Step's Verify commands, where it has a `verify:` block. */
      verify?: string[]
    }
  | { kind: 'model'; backend: string | null; model: string | null }
  | { kind: 'condition'; value: string | null; branches: Branch[] }
  | {
      kind: 'repeat'
      /** How many Passes at most, as written. */
      max: string | null
      /** What ends it: a field of a body Step's output and the values that do. */
      until: Clause
      /** The clauses of an `until` written as a list, which `until` then leaves empty; else null. */
      untilList: Clause[] | null
      /** `last_pass`, as written. */
      lastPass: string | null
      /** The body, as the one branch it has, named `steps`. */
      branches: Branch[]
    }
  | { kind: 'issue'; comment: string | null }
  | {
      kind: 'task'
      add: string[]
      remove: string[]
      note: string | null
      category: string | null
      /** `supersedes:` as written, or null where the file says nothing. */
      supersedes: string | null
    }
  | { kind: 'notify'; message: string | null }
  | {
      kind: 'gate'
      message: string | null
      /** The names of the answers, whether the file writes each as a name or as `{answer, does}`. */
      answers: string[]
      /** Where each name is written, which is inside the item where it is an object. */
      answerPaths: Path[]
      /** Each answer's `findings`, or '' where it has none; left out where no answer has one. */
      answerFindings?: string[]
    }
  | {
      kind: 'delegate'
      tasks: string | null
      workflow: string | null
      approvedBy: string | null
      /** There where an Agent may resolve the Conflicts a Child Run meets, with no Gate after. */
      resolve?: true
    }
  | { kind: 'join'; delegate: string | null }
  | {
      kind: 'combine'
      join: string | null
      /** There where an Agent may resolve the Conflicts the step meets (ADR-0038). */
      resolve?: true
    }
  | { kind: 'merge' }

/** One key and its plain value, as a flat mapping's entry. */
export type WrittenPair = { key: string; value: string }

/**
 * One key a Step sets, with its value as text (a list or mapping as compact JSON), and the shape
 * of that value where it has one: `items` for a list of plain values, `pairs` for a mapping of
 * plain values, `nested` for a list or mapping that holds another.
 */
export type WrittenField = {
  key: string
  value: string
  items?: string[]
  pairs?: WrittenPair[]
  nested?: true
}

export type TreeStep = StepContent & {
  id: string
  path: Path
  range: SourceRange
  /** Every key the Step sets besides `id`, `type` and its branches, in file order. */
  fields: WrittenField[]
}

export type StepKind = StepContent['kind']

const KINDS: StepKind[] = [
  'agent',
  'model',
  'condition',
  'repeat',
  'issue',
  'task',
  'notify',
  'gate',
  'delegate',
  'join',
  'combine',
  'merge',
]

export type TreeReading = { tree: StepList; reason: null } | { tree: null; reason: string }

/** The branches a Step holds: a Condition's cases, or a Repeat's body as its one branch. */
export const branchesOf = (step: TreeStep): Branch[] =>
  step.kind === 'condition' || step.kind === 'repeat' ? step.branches : []

export const samePath = (a: Path, b: Path) =>
  a.length === b.length && a.every((part, i) => part === b[i])

/** The Step of the tree that stands at `path`, or null. */
export function stepAt(list: StepList, path: Path): TreeStep | null {
  for (const step of list.steps) {
    if (samePath(step.path, path)) return step
    for (const branch of branchesOf(step)) {
      const found = stepAt(branch, path)
      if (found) return found
    }
  }
  return null
}

/** The first Step of the tree with this id, or null. */
export function stepById(list: StepList, id: string): TreeStep | null {
  for (const step of list.steps) {
    if (step.id === id) return step
    for (const branch of branchesOf(step)) {
      const found = stepById(branch, id)
      if (found) return found
    }
  }
  return null
}

/** Whether no Step follows the one at `path` in its list. */
export const isLast = (tree: StepList, path: Path): boolean =>
  stepAt(tree, [...path.slice(0, -1), (path.at(-1) as number) + 1]) === null

/** Why there is no tree; the message is for you. */
class Unreadable extends Error {}

export function readStepTree(text: string): TreeReading {
  try {
    return { tree: readSteps(parse(text)), reason: null }
  } catch (error) {
    if (error instanceof Unreadable) return { tree: null, reason: error.message }
    // The parser, and the reading of what it parsed, recurse as deep as the file nests.
    if (error instanceof RangeError) {
      return { tree: null, reason: 'The file is nested too deeply to read.' }
    }
    throw error
  }
}

function parse(text: string): Document {
  const lines = new LineCounter()
  const lineAt = (offset: number) => lines.linePos(offset).line
  // The `core` schema even under a `%YAML 1.1` directive: only `true` and `false` are booleans.
  const document = parseDocument(text, {
    schema: 'core',
    lineCounter: lines,
    prettyErrors: false,
  })
  // cdeck accepts a key written twice, so say that only where nothing else is wrong.
  const broken = document.errors.find((error) => error.code !== 'DUPLICATE_KEY')
  if (broken) {
    throw new Unreadable(
      `The file can't be read as YAML (line ${lineAt(broken.pos[0])}): ${broken.message}`,
    )
  }
  if (document.errors.length > 0) {
    throw new Unreadable(
      `A key is written twice in one mapping (line ${lineAt(document.errors[0].pos[0])}), ` +
        'which only the YAML view can edit.',
    )
  }
  visit(document, {
    Alias(_, alias) {
      if (!alias.resolve(document)) {
        throw new Unreadable(`The file can't be read as YAML: there is no anchor ${alias.source}.`)
      }
    },
    Pair(_, pair) {
      const key = pair.key
      if (isScalar(key) && key.value === '<<' && key.type === Scalar.PLAIN) {
        throw new Unreadable(
          `The file uses a \`<<\` merge key (line ${lineAt(key.range![0])}), ` +
            'which only the YAML view can edit.',
        )
      }
    },
  })
  return document
}

function readSteps(document: Document): StepList {
  /** The node meant, following an alias; null where nothing, or an empty value, is written. */
  const meant = (node: unknown): Node | null => {
    const found = isAlias(node) ? node.resolve(document) : (node as Node | null | undefined)
    return !found || (isScalar(found) && found.value === null) ? null : found
  }

  /** A single value as text: a string as it is, anything else as it is written. */
  const textOf = (node: Scalar): string =>
    typeof node.value === 'string' ? node.value : (node.source ?? String(node.value))

  const text = (node: unknown, where: string): string | null => {
    const found = meant(node)
    if (!found) return null
    if (!isScalar(found)) throw new Unreadable(`\`${where}\` is not a single value.`)
    return textOf(found)
  }

  const items = (node: unknown, where: string): unknown[] => {
    const found = meant(node)
    if (!found) return []
    if (!isSeq(found)) throw new Unreadable(`\`${where}\` is not a list.`)
    return (found as YAMLSeq).items
  }

  const texts = (node: unknown, where: string): string[] =>
    items(node, where).map((item, index) => text(item, `${where}[${index}]`) ?? '')

  /** The `run` of each command of a `verify:` block, empty where one has none. */
  const verifyRuns = (node: unknown, where: string): string[] =>
    items((meant(node) as YAMLMap).get('commands', true), `${where}.verify.commands`).map(
      (command, index) => {
        const found = meant(command)
        return isMap(found)
          ? (text(found.get('run', true), `${where}.verify.commands[${index}].run`) ?? '')
          : ''
      },
    )

  /** The names of a Gate's answers, each a text or the `answer` of an object, and where each is. */
  const answerNames = (node: unknown, path: Path, where: string) => {
    const names: string[] = []
    const paths: Path[] = []
    const findings: string[] = []
    items(node, where).forEach((item, index) => {
      const at = `${where}[${index}]`
      const found = meant(item)
      if (isMap(found)) {
        names.push(text(found.get('answer', true), `${at}.answer`) ?? '')
        paths.push([...path, index, 'answer'])
        findings.push(text(found.get('findings', true), `${at}.findings`) ?? '')
      } else {
        names.push(text(item, at) ?? '')
        paths.push([...path, index])
        findings.push('')
      }
    })
    return { names, paths, findings }
  }

  /** The lists of Steps being read, to refuse one that an alias puts inside itself. */
  const within = new Set<Node>()

  const stepList = (node: unknown, path: Path, where: string): StepList => {
    const list = meant(node)
    if (list && within.has(list)) throw new Unreadable(`\`${where}\` contains itself.`)
    const written = items(node, where)
    if (list) within.add(list)
    const steps = written.map((item, index) => step(item, [...path, index], `${where}[${index}]`))
    if (list) within.delete(list)
    return { path, steps }
  }

  const step = (node: unknown, path: Path, where: string): TreeStep => {
    const map = meant(node)
    if (!isMap(map)) throw new Unreadable(`\`${where}\` is not a mapping.`)
    const id = text(map.get('id', true), `${where}.id`)
    if (id === null) throw new Unreadable(`\`${where}.id\` is missing.`)
    const type = text(map.get('type', true), `${where}.type`)
    const kind = KINDS.find((known) => known === type)
    if (!kind) throw new Unreadable(`\`${where}.type\` is not a kind of Step.`)
    const [start, end] = (node as Node).range!
    return {
      id,
      path,
      range: [start, end],
      fields: written(kind, map),
      ...content(kind, map, path, where),
    }
  }

  /**
   * A key's value as text: a single value as it is, a list or mapping as compact JSON, with its
   * shape sorted out here, before the text is cut short anywhere.
   */
  const valueField = (key: string, node: unknown): WrittenField => {
    const found = meant(node)
    if (!found) return { key, value: '' }
    if (isScalar(found)) return { key, value: textOf(found) }
    const json: unknown = found.toJSON(document)
    const value = JSON.stringify(json)
    if (Array.isArray(json)) {
      return json.every(isPlain) ? { key, value, items: json.map(plainText) } : { key, value, nested: true }
    }
    if (json !== null && typeof json === 'object') {
      const entries = Object.entries(json)
      return entries.every(([, item]) => isPlain(item))
        ? { key, value, pairs: entries.map(([name, item]) => ({ key: name, value: plainText(item) })) }
        : { key, value, nested: true }
    }
    return { key, value }
  }

  const written = (kind: StepKind, map: YAMLMap): WrittenField[] =>
    map.items.flatMap(({ key, value }) => {
      if (!isScalar(key)) return []
      const name = textOf(key)
      const branch =
        (kind === 'condition' && (name === 'cases' || name === 'otherwise')) ||
        (kind === 'repeat' && name === 'steps')
      if (name === 'id' || name === 'type' || branch) return []
      return [valueField(name, value)]
    })

  const content = (kind: StepKind, map: YAMLMap, path: Path, where: string): StepContent => {
    const field = (key: string) => map.get(key, true)
    const one = (key: string) => text(field(key), `${where}.${key}`)
    const many = (key: string) => texts(field(key), `${where}.${key}`)
    switch (kind) {
      case 'agent': {
        const written = meant(field('changes_files'))
        const changes = written === null ? true : isScalar(written) ? written.value : written
        if (typeof changes !== 'boolean') {
          throw new Unreadable(`\`${where}.changes_files\` is not true or false.`)
        }
        return {
          kind,
          skill: one('skill'),
          changesFiles: changes,
          grants: many('grants'),
          ...(isMap(meant(field('verify'))) && { verify: verifyRuns(field('verify'), where) }),
        }
      }
      case 'model':
        return { kind, backend: one('backend'), model: one('model') }
      case 'condition':
        return {
          kind,
          value: one('value'),
          branches: branches(map, path, where),
        }
      case 'repeat': {
        const until = meant(field('until'))
        const body = stepList(field('steps'), [...path, 'steps'], `${where}.steps`)
        const clause = (node: unknown, at: string): Clause => {
          const written = meant(node)
          return isMap(written)
            ? {
                value: text(written.get('value', true), `${at}.value`),
                in: texts(written.get('in', true), `${at}.in`),
              }
            : { value: null, in: [] }
        }
        return {
          kind,
          max: one('max'),
          until: clause(until, `${where}.until`),
          untilList: isSeq(until)
            ? until.items.map((item, index) => clause(item, `${where}.until[${index}]`))
            : null,
          lastPass: one('last_pass'),
          branches: [{ ...body, name: 'steps', otherwise: false }],
        }
      }
      case 'issue':
        return { kind, comment: one('comment') }
      case 'task':
        return {
          kind,
          add: many('add'),
          remove: many('remove'),
          note: one('note'),
          category: one('category'),
          supersedes: one('supersedes'),
        }
      case 'notify':
        return { kind, message: one('message') }
      case 'gate': {
        const answers = answerNames(field('answers'), [...path, 'answers'], `${where}.answers`)
        return {
          kind,
          message: one('message'),
          answers: answers.names,
          answerPaths: answers.paths,
          ...(answers.findings.some(Boolean) && { answerFindings: answers.findings }),
        }
      }
      case 'delegate':
        return {
          kind,
          tasks: one('tasks'),
          workflow: one('workflow'),
          approvedBy: one('approved_by'),
          ...(isMap(meant(field('resolve'))) && { resolve: true as const }),
        }
      case 'join':
        return { kind, delegate: one('delegate') }
      case 'combine':
        return {
          kind,
          join: one('join'),
          ...(isMap(meant(field('resolve'))) && { resolve: true as const }),
        }
      case 'merge':
        return { kind }
    }
  }

  const branches = (map: YAMLMap, path: Path, where: string): Branch[] => {
    const cases = meant(map.get('cases', true))
    if (cases && !isMap(cases)) throw new Unreadable(`\`${where}.cases\` is not a mapping.`)
    const found = ((cases as YAMLMap | null)?.items ?? []).map(({ key, value }): Branch => {
      if (!isScalar(key)) throw new Unreadable(`A key of \`${where}.cases\` is not a single value.`)
      const name = textOf(key)
      return {
        name,
        otherwise: false,
        ...stepList(value, [...path, 'cases', key.value as PathKey], `${where}.cases.${name}`),
      }
    })
    if (map.has('otherwise')) {
      found.push({
        name: 'otherwise',
        otherwise: true,
        ...stepList(map.get('otherwise', true), [...path, 'otherwise'], `${where}.otherwise`),
      })
    }
    return found
  }

  const root = meant(document.contents)
  if (!isMap(root)) throw new Unreadable('The file is not a mapping.')
  const steps = root.get('steps', true)
  if (!isSeq(meant(steps))) throw new Unreadable('`steps` is not a list.')
  return stepList(steps, ['steps'], 'steps')
}

/** A value that is neither a list nor a mapping. */
const isPlain = (value: unknown): value is string | number | boolean | null =>
  value === null || ['string', 'number', 'boolean'].includes(typeof value)

const plainText = (value: unknown): string => (typeof value === 'string' ? value : String(value))
