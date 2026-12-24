import { useId, useState, type ReactNode } from 'react'
import { Icon } from '../icons'
import { useArchivedProjects, useProjects } from '../projects/api'
import { taskNumber } from '../tasks/taskNumber'
import { ProblemText } from '../workflows/ProblemText'
import { WarningList } from '../workflows/WarningList'
import {
  readWorkflowDraftSummary,
  useAllWorkflows,
  useDiscardWorkflowDraft,
  useWorkflowDrafts,
  type WorkflowDraft,
} from '../workflows/api'
import { staleDraftQuestion } from '../workflows/draftSummary'
import {
  attentionSummary,
  groupWorkflowRows,
  isGroupOpen,
  type WorkflowGroup,
} from '../workflows/workflowGroups'
import { discardQuestion, workflowRows, type WorkflowRowView } from '../workflows/workflowRows'
import { NewWorkflowDialog } from './FileDialogs'
import { chooseGroupOpen, useGroupChoices } from './groupFolds'
import { WorkflowEditor } from './WorkflowEditor'

/** Every Workflow file, whatever the Project, or the one of them opened to be edited. */
export function WorkflowsTab({ currentProject }: { currentProject: string | null }) {
  const [open, setOpen] = useState<{ id: string; draft: WorkflowDraft | null } | null>(null)
  const openFile = (id: string) => setOpen({ id, draft: null })
  if (open !== null) {
    return (
      <WorkflowEditor
        key={open.id}
        id={open.id}
        draft={open.draft}
        onOpen={openFile}
        onClose={() => setOpen(null)}
      />
    )
  }
  return (
    <div className="workflow-list">
      <NewWorkflow onCreated={openFile} />
      <WorkflowList
        currentProject={currentProject}
        onOpen={openFile}
        onOpenDraft={(id, draft) => setOpen({ id, draft })}
      />
    </div>
  )
}

function NewWorkflow({ onCreated }: { onCreated: (id: string) => void }) {
  const [asking, setAsking] = useState(false)
  return (
    <>
      <button onClick={() => setAsking(true)}>New Workflow</button>
      {asking && <NewWorkflowDialog onCreated={onCreated} onCancel={() => setAsking(false)} />}
    </>
  )
}

/**
 * The files, under a heading for each group of `groupWorkflowRows`, which folds it. Each is a card, which in the
 * wide layout lies in a row of the grid; an invalid file is listed with its error. If the
 * Projects can't be read, the cards are one list with no headings.
 */
function WorkflowList({
  currentProject,
  onOpen,
  onOpenDraft,
}: {
  currentProject: string | null
  onOpen: (id: string) => void
  onOpenDraft: (id: string, draft: WorkflowDraft) => void
}) {
  const workflows = useAllWorkflows()
  const drafts = useWorkflowDrafts()
  const projects = useProjects()
  const archived = useArchivedProjects()
  const [reading, setReading] = useState<string | null>(null)
  // A stale Draft asks before it opens; if the summary can't be read, it opens and says so there.
  const openDraft = async (id: string, name: string, draft: WorkflowDraft) => {
    setReading(id)
    const read = await readWorkflowDraftSummary(id).catch(() => null)
    setReading(null)
    if (read?.stale && !window.confirm(staleDraftQuestion(name, draft.is_new))) return
    onOpenDraft(id, draft)
  }
  const discard = useDiscardWorkflowDraft()
  const choices = useGroupChoices()
  // Nothing is listed until the Projects are in too, or the headings would move the cards. Not
  // `isPending`, which a later try of a failed request is again.
  if (workflows.isPending || !projects.isFetched || !archived.isFetched) {
    return <p className="workflows-status">Reading…</p>
  }
  if (workflows.error) {
    return (
      <p className="workflows-status" role="alert">
        {workflows.error.message}
      </p>
    )
  }
  const rows = workflowRows(workflows.data, drafts.data ?? [])
  if (rows.length === 0) {
    return <p className="workflows-status">There are no Workflow files.</p>
  }

  const card = (row: WorkflowRowView) => (
    <li
      key={row.draftOnly ? `draft:${row.id}` : row.id}
      className="workflow-card"
      data-usable={row.usable || row.draftOnly}
    >
      <span className="workflow-card-head">
        <strong className="workflow-card-name">{row.name}</strong>
        <span className="workflow-status" data-usable={row.usable || row.draftOnly}>
          {row.statusLabel}
        </span>
      </span>
      <small className="workflow-file-name">{row.fileName}</small>
      {row.description && (
        <small className="workflow-card-description">{row.description}</small>
      )}
      <small className="workflow-card-meta">
        <span className="muted">Projects:</span> {row.projects?.join(', ') || 'Unknown'}
      </small>
      {row.draft && (
        <small className="workflow-card-meta workflow-draft">
          <span className="workflow-draft-mark">Draft</span>{' '}
          {row.draft.isNew ? 'A new file' : 'A change to this file'}
          {row.draft.taskNumber !== null && ` · ${taskNumber(row.draft.taskNumber)}`}
          {row.draft.reason && ` · ${row.draft.reason}`}
        </small>
      )}
      {row.problem && (
        <small role="alert" className="workflow-problem">
          <ProblemText message={row.problem} />
        </small>
      )}
      <WarningList warnings={row.warnings} />
      {row.trigger && (
        <small className="workflow-card-meta">
          <span className="muted">Trigger</span> <code>{row.trigger.label}</code>{' '}
          <span className="workflow-trigger" data-state={row.trigger.state}>
            {row.trigger.stateLabel}
          </span>
          {row.triggerNote && ` · ${row.triggerNote}`}
        </small>
      )}
      {row.canOpenDraft && (
        <button
          aria-label={`Open draft of ${row.name}`}
          disabled={reading !== null}
          onClick={() =>
            void openDraft(row.id, row.name, drafts.data!.find((d) => d.file_id === row.id)!)
          }
        >
          Open draft
        </button>
      )}
      {row.canDiscard && (
        <button
          aria-label={`Discard draft of ${row.name}`}
          disabled={discard.isPending}
          onClick={() => {
            if (window.confirm(discardQuestion(row)))
              discard.mutate({ fileId: row.id, submitted: row.draft!.createdAt })
          }}
        >
          Discard
        </button>
      )}
      {discard.error && discard.variables?.fileId === row.id && (
        <small role="alert" className="workflow-problem">
          {discard.error.message}
        </small>
      )}
      {row.canEdit && (
        <button aria-label={`Edit ${row.name}`} onClick={() => onOpen(row.id)}>
          Edit
        </button>
      )}
    </li>
  )

  // An archived Project is still one a file can name: its group comes after the others.
  const names =
    projects.data && archived.data && [...projects.data, ...archived.data].map((p) => p.name)
  if (!names) {
    const error = projects.error ?? archived.error
    return (
      <>
        {error && (
          <p className="workflows-status" role="alert">
            The files are not grouped by Project: {error.message}
          </p>
        )}
        <ul className="run-list">{rows.map(card)}</ul>
      </>
    )
  }
  return (
    <div className="run-stack">
      {groupWorkflowRows(rows, names).map((group) => {
        const open = isGroupOpen(group.key, currentProject, choices)
        return (
          <Group key={group.key} group={group} open={open}>
            {group.rows.map(card)}
          </Group>
        )
      })}
    </div>
  )
}

/** A group under its heading, which is pressed to fold it. Folded, it says what needs attention. */
function Group({
  group,
  open,
  children,
}: {
  group: WorkflowGroup
  open: boolean
  children: ReactNode
}) {
  const listId = useId()
  const attention = open ? '' : attentionSummary(group.rows)
  return (
    <section className="run-group" aria-label={group.title}>
      <h2 className="run-group-title">
        <button
          type="button"
          className="desk-section-toggle workflow-group-toggle"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          onClick={() => chooseGroupOpen(group.key, !open)}
        >
          <Icon name="chevronRight" className="desk-section-chevron" />
          <span className="workflow-group-label">
            <span className="workflow-group-name">{group.title}</span>
            <span className="desk-count">{group.rows.length}</span>
            {attention && <span className="workflow-group-attention">{attention}</span>}
          </span>
        </button>
      </h2>
      {open && (
        <ul id={listId} className="run-list">
          {children}
        </ul>
      )}
    </section>
  )
}
