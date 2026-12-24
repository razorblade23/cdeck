import { Icon } from '../icons'
import { taskNumber } from '../tasks/taskNumber'
import { Callout, Panel } from '../page'
import type { Project } from './api'
import {
  discardQuestion,
  draftSummaryView,
  type ProjectDraft,
  type ProjectDraftSummary,
} from './projectDraft'
import { useDiscardProjectDraft, useProjectDraftRead, useProjectDrafts } from './projectDraftApi'
import type { ProjectDraftInForm } from './useProjectDraftInForm'

/** Past this many, the Tasks a Draft moves are folded. */
const FOLD_MOVES = 5

/**
 * At the top of Edit project while the Project has a Draft: who wrote it and why, what it would
 * change, and Open draft and Discard. Once a Draft is opened the panel stays with that one, and
 * says when a newer one has arrived.
 */
export function ProjectDraftPanel({
  project,
  draft,
  saving,
}: {
  project: Project
  draft: ProjectDraftInForm
  /** The form is being saved, which must not have its lists replaced meanwhile. */
  saving: boolean
}) {
  const drafts = useProjectDrafts()
  const current = drafts.data?.find((d) => d.project_id === project.id)
  const read = useProjectDraftRead(project.id, current?.created_at)
  const discard = useDiscardProjectDraft(project.id)
  if (drafts.error && !drafts.data) {
    return (
      <Callout tone="danger" role="alert">
        Couldn&apos;t look for a Draft: {drafts.error.message}
      </Callout>
    )
  }
  const { opened } = draft
  if (!current) {
    if (!opened || saving || discard.isPending || !drafts.data) return null
    return (
      <Callout tone="warning" role="status">
        The Draft you opened has been discarded elsewhere. The lists below still hold it as unsaved
        changes.
      </Callout>
    )
  }

  const shown: ProjectDraft = opened?.draft ?? current
  const newer = opened !== null && opened.draft.created_at !== current.created_at
  // The summary of the Draft shown, and never of another.
  const live = read.data?.draft.created_at === shown.created_at ? read.data : null
  const summary = live?.summary ?? opened?.summary ?? null
  const failure = read.error?.message ?? live?.summaryFailure

  return (
    <Panel
      id="project-draft"
      icon="workflow"
      title={
        // One item of the heading's row, so that its words wrap as a sentence does.
        <span>
          <span className="workflow-draft-mark">Draft</span> of Kinds, Areas and Tracks
        </span>
      }
      description={
        <>
          {shown.task_number != null && `${taskNumber(shown.task_number)} · `}
          {shown.reason}
        </>
      }
    >
      <div className="project-draft">
        {opened && (
          <p className="project-draft-opened" role="status">
            Opened. The lists below hold the Draft; nothing takes effect until you Save.
          </p>
        )}
        {newer && (
          <Callout tone="warning" role="status">
            A newer Draft has arrived{current.task_number != null && ` from ${taskNumber(current.task_number)}`}:{' '}
            {current.reason}
          </Callout>
        )}
        {summary ? (
          <Summary project={project} draft={shown} summary={summary} />
        ) : failure ? (
          <Callout tone="danger" role="alert">
            Couldn&apos;t summarise the Draft: {failure}
          </Callout>
        ) : (
          <p className="muted">Loading…</p>
        )}
        <div className="form-actions">
          <button
            type="button"
            data-variant={opened && !newer ? undefined : 'primary'}
            disabled={draft.opening || saving}
            onClick={() => void draft.open()}
          >
            {draft.opening ? 'Opening…' : newer ? 'Open newer draft' : 'Open draft'}
          </button>
          <button
            type="button"
            data-variant="danger"
            disabled={discard.isPending || draft.opening || saving}
            onClick={() => {
              if (!window.confirm(discardQuestion(project.name, opened !== null && !newer))) return
              discard.mutate(current.created_at, {
                onSuccess: () => {
                  if (opened && !newer) draft.discarded()
                },
              })
            }}
          >
            {discard.isPending ? 'Discarding…' : newer ? 'Discard newer draft' : 'Discard'}
          </button>
        </div>
        {draft.failure && (
          <p role="alert">Couldn&apos;t open the Draft: {draft.failure}</p>
        )}
        {discard.error && <p role="alert">{discard.error.message}</p>}
      </div>
    </Panel>
  )
}

function Summary({
  project,
  draft,
  summary,
}: {
  project: Project
  draft: ProjectDraft
  summary: ProjectDraftSummary
}) {
  const view = draftSummaryView(project, draft, summary)
  const moves = (
    <ul className="project-draft-list">
      {view.moves.map((move) => (
        <li key={move}>{move}</li>
      ))}
    </ul>
  )
  return (
    <>
      {view.stale && (
        <Callout tone="warning" role="status">
          The Kinds, Areas or Tracks have changed since this Draft was written. The summary compares
          it with the Project as it is now.
        </Callout>
      )}
      {view.blocks.length > 0 && (
        <Callout tone="warning" role="status">
          <strong>Blocks the save</strong>
          <ul className="project-draft-list">
            {view.blocks.map((refusal) => (
              <li key={refusal}>{refusal}</li>
            ))}
          </ul>
        </Callout>
      )}
      {view.neverMatch.map((line) => (
        <Callout key={line} tone="warning" role="status">
          {line}
        </Callout>
      ))}
      {view.empty && <p className="muted">It changes nothing.</p>}
      {view.lists.map((list) => (
        <section key={list.list} className="project-draft-changes">
          <h3>{list.list}</h3>
          <dl className="workflow-draft-lines">
            {list.lines.map((line) => (
              <div key={line.label}>
                <dt>{line.label}</dt>
                <dd>{line.items.join(', ')}</dd>
              </div>
            ))}
            {list.changed.map((entry) => (
              <div key={entry.name}>
                <dt>Changed {entry.name}</dt>
                <dd>
                  <span className="muted">was</span> {entry.before}
                  <br />
                  <span className="muted">becomes</span> {entry.after}
                </dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
      {view.moves.length > FOLD_MOVES ? (
        <details className="disclosure">
          <summary>
            <Icon name="chevronRight" className="disclosure-chevron" />
            {view.movesHeading}
          </summary>
          <div className="disclosure-body">{moves}</div>
        </details>
      ) : (
        view.moves.length > 0 && (
          <section className="project-draft-changes">
            <h3>{view.movesHeading}</h3>
            {moves}
          </section>
        )
      )}
    </>
  )
}
