/**
 * The fields of each kind of Step in the editor's panel.
 */
import { useAllWorkflows } from '../workflows/api'
import type { StepKind, TreeStep } from '../workflows/stepTree'
import { FixChecksFields } from './FixChecksFields'
import { MergeResolveFields } from './MergeResolveFields'
import { ListField, type Source, TextField } from './Fields'
import { NoteCategoryFields } from './NotesSettings'
import { ChoicePicker, StepPicker } from './Pickers'
import { ResolveFields } from './ResolveFields'

export type Props<K extends StepKind> = { source: Source; step: Extract<TreeStep, { kind: K }> }

export function NotifyFields({ source, step }: Props<'notify'>) {
  return (
    <TextField
      source={source}
      path={[...step.path, 'message']}
      label="Message"
      value={step.message}
      multiline
    />
  )
}

export function GateFields({ source, step }: Props<'gate'>) {
  return (
    <>
      <TextField
        source={source}
        path={[...step.path, 'message']}
        label="Message"
        value={step.message}
        multiline
      />
      <ListField
        source={source}
        path={[...step.path, 'answers']}
        label="Answers"
        item="Answer"
        values={step.answers}
        textPaths={step.answerPaths}
      />
    </>
  )
}

export function TaskFields({ source, step }: Props<'task'>) {
  return (
    <>
      <ListField
        source={source}
        path={[...step.path, 'add']}
        label="Labels to add"
        item="Label to add"
        values={step.add}
        optional
      />
      <ListField
        source={source}
        path={[...step.path, 'remove']}
        label="Labels to remove"
        item="Label to remove"
        values={step.remove}
        optional
      />
      <TextField
        source={source}
        path={[...step.path, 'note']}
        label="Note"
        value={step.note}
        optional
        multiline
      />
      <NoteCategoryFields source={source} path={step.path} />
    </>
  )
}

export function IssueFields({ source, step }: Props<'issue'>) {
  return (
    <TextField
      source={source}
      path={[...step.path, 'comment']}
      label="Comment"
      value={step.comment}
      multiline
    />
  )
}

/**
 * A Delegate step's fields: the Task step whose Child Tasks it runs, the Workflow they carry out,
 * the Gate that approves them, and whether an Agent resolves the Conflicts its Child Runs meet.
 */
export function DelegateFields({ source, step }: Props<'delegate'>) {
  const workflows = useAllWorkflows()
  const ids = [...new Set((workflows.data ?? []).map((workflow) => workflow.id))].sort()
  return (
    <>
      <StepPicker
        source={source}
        step={step}
        field="tasks"
        label="Child Tasks from"
        value={step.tasks}
        kind="task"
        none="No Task step before this step."
      />
      <ChoicePicker
        source={source}
        path={[...step.path, 'workflow']}
        label="Workflow of the Child Runs"
        value={step.workflow}
        choices={ids}
        none="No Workflow to choose."
        wait={workflows.isPending}
      />
      <StepPicker
        source={source}
        step={step}
        field="approved_by"
        label="Approved by"
        value={step.approvedBy}
        kind="gate"
        none="No Gate before this step."
      />
      <ResolveFields
        source={source}
        path={step.path}
        note="Without it a Conflict a Child Run meets when merging its blockers fails that Run. With it an Agent resolves them, and cannot ask. No Gate follows, so the Resolution counts at once, and the Child Run's own tests, review and Merge checks verify it."
      />
    </>
  )
}

/** A Join step's field: the Delegate step it waits for, chosen among those before it. */
export function JoinFields({ source, step }: Props<'join'>) {
  return (
    <StepPicker
      source={source}
      step={step}
      field="delegate"
      label="Waits for"
      value={step.delegate}
      kind="delegate"
      none="No Delegate step before this step."
    />
  )
}

/**
 * A Merge step's fields: the Project says whether it may merge and how, so what is set here is
 * whether an Agent resolves its Conflicts and fixes its failed checks.
 */
export function MergeFields({ source, step }: Props<'merge'>) {
  return (
    <>
      <small className="muted">
        Merges the Task&apos;s Pull request. How it merges (the Merge method) and whether it waits
        for checks come from the Project, not from this Step. It is Skipped while the Project&apos;s
        Let Runs merge without you is off, or the Task&apos;s Track does not say May merge without
        you. Only a Condition or a Notify Step may come after it, and an Agent Step that changes
        files, or a Combine Step, must come before it.
      </small>
      <MergeResolveFields source={source} path={step.path} />
      <FixChecksFields source={source} path={step.path} />
    </>
  )
}
