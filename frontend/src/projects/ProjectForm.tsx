import { useState, type FormEvent } from 'react'
import { Icon } from '../icons'
import { useNarrowScreen } from '../layout'
import { Callout, Panel } from '../page'
import { useAllWorkflows } from '../workflows/api'
import { pickerChoices } from '../workflows/trackRun'
import {
  useMergeMethods,
  useParallelSessionsAvailability,
  type Project,
} from './api'

import { ColourField } from './ColourField'
import { projectColour } from './colour'
import { methodChoice } from './merging'

export type ProjectFormValues = {
  name: string
  working_dir: string
  github_repo: string | null
  /** Only when editing: a new Project has Parallel Sessions off. */
  parallel_sessions?: boolean
  /** Only when editing, and only if it was changed: the colour chosen, as `#rrggbb`. */
  colour?: string
  /** Only when editing, and only if it was changed: the Workflow picked for Triage, null for none. */
  triage_workflow?: string | null
  /** Only when editing, and only if a Workflow was changed: the Project's Tracks, whole. */
  tracks?: Project['tracks']
  /** Only when editing, and only if it was changed: merge, squash or rebase. */
  merge_method?: string
  /** Only when editing, and only if it was changed: Let Runs merge without you. */
  merge_without_you?: boolean
  /** Only when editing, and only if it was changed: Wait for checks. */
  wait_for_checks?: boolean
}

/** The Workflow of each Track by its name, as the form holds them; `human` is no Workflow. */
type Picks = Record<string, string>

const picksOf = (project: Project | undefined): Picks =>
  Object.fromEntries((project?.tracks ?? []).map((rule) => [rule.name, rule.workflow]))

/** What a Track's rule says, in a few words: Kind, Effort and Areas it matches, if any. */
function ruleText(rule: Project['tracks'][number]): string {
  const parts = [
    rule.kinds && `Kind ${rule.kinds.join(' or ')}`,
    rule.efforts && `Effort ${rule.efforts.join(' or ')}`,
    rule.areas && `Area ${rule.areas.join(' or ')}`,
  ].filter(Boolean)
  return parts.length === 0 ? 'everything else' : parts.join(', ')
}

type Props = {
  /** Existing Project when editing; omitted when creating. */
  project?: Project
  submitLabel: string
  pending: boolean
  error: string | null
  onSubmit: (values: ProjectFormValues) => void
  onCancel?: () => void
}

export function ProjectForm({ project, submitLabel, pending, error, onSubmit, onCancel }: Props) {
  const [name, setName] = useState(project?.name ?? '')
  const [workingDir, setWorkingDir] = useState(project?.working_dir ?? '')
  const [githubRepo, setGithubRepo] = useState(project?.github_repo ?? '')
  const [parallelSessions, setParallelSessions] = useState(project?.parallel_sessions ?? false)
  const [mergeMethod, setMergeMethod] = useState(project?.merge_method ?? 'merge')
  const [mergeWithoutYou, setMergeWithoutYou] = useState(project?.merge_without_you ?? false)
  const [waitForChecks, setWaitForChecks] = useState(project?.wait_for_checks ?? true)
  const [triagePick, setTriagePick] = useState(project?.triage_workflow ?? '')
  const [picks, setPicks] = useState<Picks>(picksOf(project))
  // The colour the form opened with; one never chosen stays automatic unless it is changed here.
  const openedColour = project ? projectColour(project) : ''
  const [colour, setColour] = useState(openedColour)
  const narrow = useNarrowScreen()

  // The repo being given up on save, if any. Capitalisation alone is not a change.
  const oldRepo = project?.github_repo
  const droppedRepo =
    oldRepo && oldRepo.toLowerCase() !== githubRepo.trim().toLowerCase() ? oldRepo : null

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    onSubmit({
      name,
      working_dir: workingDir,
      github_repo: githubRepo.trim() === '' ? null : githubRepo.trim(),
      colour: project && colour !== openedColour ? colour : undefined,
      parallel_sessions: project ? parallelSessions : undefined,
      merge_method: project && mergeMethod !== project.merge_method ? mergeMethod : undefined,
      merge_without_you:
        project && mergeWithoutYou !== project.merge_without_you ? mergeWithoutYou : undefined,
      wait_for_checks:
        project && waitForChecks !== project.wait_for_checks ? waitForChecks : undefined,
      triage_workflow:
        project && triagePick !== (project.triage_workflow ?? '') ? triagePick || null : undefined,
      tracks:
        project && project.tracks.some((rule) => picks[rule.name] !== rule.workflow)
          ? project.tracks.map((rule) => ({ ...rule, workflow: picks[rule.name] ?? rule.workflow }))
          : undefined,
    })
  }

  return (
    <form onSubmit={handleSubmit} className={narrow ? 'page-form fits-phone' : 'page-form'}>
      <Panel
        id="project-basics"
        icon="folder"
        title="Project"
      >
        <div className="fields">
          <label className="field">
            <span className="field-label">Name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} required autoFocus />
          </label>
          {project && <ColourField value={colour} name={name} onChange={setColour} />}
          <label className="field">
            <span className="field-label">Working directory</span>
            <input
              className="field-data"
              value={workingDir}
              onChange={(e) => setWorkingDir(e.target.value)}
              placeholder="/home/me/code/my-repo"
              required
            />
            <span className="field-hint">An absolute path.</span>
          </label>
          <label className="field">
            <span className="field-label">
              GitHub repo <span className="field-optional">Optional</span>
            </span>
            <input
              className="field-data"
              value={githubRepo}
              onChange={(e) => setGithubRepo(e.target.value)}
              placeholder="owner/name"
            />
            <span className="field-hint">As owner/name.</span>
          </label>
          {droppedRepo && (
            <Callout tone="warning" role="status">
              Saving unlinks {droppedRepo}: this Project&apos;s Linked Tasks become Local Tasks,
              and its dismissed Issues and Sync status are forgotten.
            </Callout>
          )}
        </div>
      </Panel>
      {project && (
        <ParallelSessionsSwitch
          projectId={project.id}
          on={parallelSessions}
          onChange={setParallelSessions}
        />
      )}
      {project && (
        <TrackPickers
          project={project}
          triage={triagePick}
          onTriage={setTriagePick}
          picks={picks}
          onChange={setPicks}
        />
      )}
      {project && (
        <MergingPanel
          project={project}
          method={mergeMethod}
          onMethodChange={setMergeMethod}
          mergeWithoutYou={mergeWithoutYou}
          onMergeWithoutYouChange={setMergeWithoutYou}
          waitForChecks={waitForChecks}
          onWaitForChecksChange={setWaitForChecks}
        />
      )}
      {error && (
        <Callout tone="danger" role="alert">
          {error}
        </Callout>
      )}
      <div className="form-actions">
        <button type="submit" data-variant="primary" disabled={pending}>
          <Icon name={project ? 'check' : 'plus'} />
          {submitLabel}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}

/**
 * The Parallel Sessions switch. It can't be turned on while the saved working directory is not in a
 * git repository, but it can always be turned off.
 */
function ParallelSessionsSwitch(props: {
  projectId: number
  on: boolean
  onChange: (on: boolean) => void
}) {
  const availability = useParallelSessionsAvailability(props.projectId)
  const reason = availability.data?.unavailable_reason
  return (
    <Panel id="project-sessions" icon="layers" title="Sessions">
      <label className="setting-row">
        <span className="setting-text">
          <span className="setting-label">Parallel Sessions</span>
          <span className="setting-description">
            Each Task&apos;s Sessions run in a Worktree of its own, on its own branch.
          </span>
        </span>
        <input
          type="checkbox"
          role="switch"
          className="switch"
          aria-label="Parallel Sessions"
          checked={props.on}
          disabled={!props.on && !availability.data?.available}
          onChange={(e) => props.onChange(e.target.checked)}
        />
      </label>
      {availability.data && !availability.data.available && (
        <Callout tone="warning" role="status">
          Unavailable for the saved working directory: {reason}
        </Callout>
      )}
      {availability.error && (
        <Callout tone="danger" role="alert">
          Could not check whether Parallel Sessions is available: {availability.error.message}
        </Callout>
      )}
    </Panel>
  )
}

/**
 * The Merging heading of Edit project: the Merge method, whether Runs may merge without you and
 * whether a Merge step waits for checks.
 */
function MergingPanel(props: {
  project: Project
  method: string
  onMethodChange: (method: string) => void
  mergeWithoutYou: boolean
  onMergeWithoutYouChange: (on: boolean) => void
  waitForChecks: boolean
  onWaitForChecksChange: (on: boolean) => void
}) {
  const hasRepo = props.project.github_repo !== null
  return (
    <Panel
      id="project-merging"
      icon="pullRequest"
      title="Merging"
      description="How cdeck merges a Task's Pull request into the default branch."
    >
      <MergeWithoutYouSwitch
        on={props.mergeWithoutYou}
        onChange={props.onMergeWithoutYouChange}
        disabled={!hasRepo && !props.mergeWithoutYou}
      />
      <WaitForChecksSwitch
        on={props.waitForChecks}
        onChange={props.onWaitForChecksChange}
        disabled={!hasRepo}
      />
      {hasRepo ? (
        <MergeMethodField {...props} />
      ) : (
        <Callout tone="warning" role="status">
          Unavailable: this Project has no GitHub repo, so there is nothing to merge into. Give it
          one above, save, and come back.
        </Callout>
      )}
    </Panel>
  )
}

/**
 * Let Runs merge without you: what a Merge step of a Workflow may do. Off by default; the words
 * say what it allows, as the user is trusting work nobody has read.
 */
function MergeWithoutYouSwitch(props: {
  on: boolean
  onChange: (on: boolean) => void
  disabled: boolean
}) {
  return (
    <label className="setting-row">
      <span className="setting-text">
        <span className="setting-label">Let Runs merge without you</span>
        <span className="setting-description">
          A Run that reaches a Merge step merges the Task&apos;s Pull request, so code nobody has
          read can reach the default branch. A Workflow needs a Merge step for this to do anything.
        </span>
      </span>
      <input
        type="checkbox"
        role="switch"
        className="switch"
        aria-label="Let Runs merge without you"
        checked={props.on}
        disabled={props.disabled}
        onChange={(e) => props.onChange(e.target.checked)}
      />
    </label>
  )
}

/**
 * Wait for checks: whether a Merge step waits for the checks of the commit it merges. On by default.
 * Off, it reads no checks and GitHub alone may refuse the merge.
 */
function WaitForChecksSwitch(props: {
  on: boolean
  onChange: (on: boolean) => void
  disabled: boolean
}) {
  return (
    <label className="setting-row">
      <span className="setting-text">
        <span className="setting-label">Wait for checks</span>
        <span className="setting-description">
          A Merge step waits for the checks of the commit it merges, up to 60 minutes. Off, it does
          not look at checks: it merges, and GitHub may still refuse, for a required check.
        </span>
      </span>
      <input
        type="checkbox"
        role="switch"
        className="switch"
        aria-label="Wait for checks"
        checked={props.on}
        disabled={props.disabled}
        onChange={(e) => props.onChange(e.target.checked)}
      />
    </label>
  )
}

/** The Merge method choice, offering what the repository allows. Asked only while the form is open. */
function MergeMethodField(props: {
  project: Project
  method: string
  onMethodChange: (method: string) => void
}) {
  const methods = useMergeMethods(props.project.id)
  // Until GitHub has answered, or if the read itself failed, all three are offered.
  const choice = methodChoice(
    props.method,
    methods.data?.methods ?? ['merge', 'squash', 'rebase'],
    methods.data?.asked ?? false,
  )
  const noteId = 'merge-method-note'
  return (
    <div className="fields">
      <label className="field">
        <span className="field-label">Merge method</span>
        <select
          value={props.method}
          aria-describedby={choice.note && !methods.isPending ? noteId : undefined}
          onChange={(e) => props.onMethodChange(e.target.value)}
        >
          {choice.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <span className="field-hint">
          Used by the Merge dialog, which starts at this (you can change it for one Task there), and by Merge steps.
          {methods.isPending && ' Asking GitHub which methods the repository allows…'}
        </span>
      </label>
      {choice.note && !methods.isPending && (
        <Callout tone="warning" role="status">
          <span id={noteId}>{choice.note}</span>
        </Callout>
      )}
    </div>
  )
}

/**
 * The Workflow that Triage and each of the Project's Tracks runs, picked together: one picker
 * each, listing only the valid Workflows that name the Project. The first Track (`human`) is
 * fixed; a Track whose Workflow is `human` runs none. Which Tracks there are, and the rule of
 * each, is the Project's list (ADR-0061).
 */
function TrackPickers(props: {
  project: Project
  triage: string
  onTriage: (workflow: string) => void
  picks: Picks
  onChange: (picks: Picks) => void
}) {
  const all = useAllWorkflows()
  const loading = all.data === undefined
  const choose = (current: string, onPick: (workflow: string) => void, none: string) => (
    <select value={current} disabled={loading} onChange={(e) => onPick(e.target.value)}>
      {current === '' && <option value="">{none}</option>}
      {pickerChoices(all.data ?? [], props.project.name, current || null).map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
        </option>
      ))}
    </select>
  )
  return (
    <Panel
      id="project-tracks"
      icon="workflow"
      title="Workflow per Track"
      description={
        <>
          <strong className="inline-action">
            <Icon name="play" />
            Run
          </strong>{' '}
          on a Card begins the Workflow of the Track its Assessment gives, or Triage while it has
          none. A Track whose Workflow is human runs none.
        </>
      }
    >
      {props.project.track_pick_warning && (
        <Callout tone="danger" role="alert">
          <span style={{ whiteSpace: 'pre-line' }}>
            {props.project.track_pick_warning} Saving a changed pick clears this.
          </span>
        </Callout>
      )}
      {all.error && (
        <Callout tone="danger" role="alert">
          {all.error.message}
        </Callout>
      )}
      {props.project.tracks_never_match.map((found) => (
        <Callout key={found.place} tone="warning" role="status">
          The {props.project.tracks[found.place].name} Track can never match: the{' '}
          {props.project.tracks[found.caught_by].name} Track above it matches all it would.
        </Callout>
      ))}
      <div className="track-picks">
        <label className="track-pick">
          <span className="track-name">Triage</span>
          {choose(props.triage, props.onTriage, '(none: blocks Runs on a Task with no Track)')}
        </label>
        {props.project.tracks.map((rule, place) => (
          <label key={rule.name} className="track-pick">
            <span className="track-name">
              {rule.name} <small className="muted">{ruleText(rule)}</small>
            </span>
            {place === 0 ? (
              <span className="muted">human</span>
            ) : (
              <select
                value={props.picks[rule.name] ?? ''}
                disabled={loading}
                onChange={(e) => props.onChange({ ...props.picks, [rule.name]: e.target.value })}
              >
                {(props.picks[rule.name] ?? '') === '' && (
                  <option value="">(none: blocks Runs on this Track)</option>
                )}
                <option value="human">human (no Workflow)</option>
                {pickerChoices(
                  all.data ?? [],
                  props.project.name,
                  ['', 'human'].includes(props.picks[rule.name] ?? '')
                    ? null
                    : props.picks[rule.name],
                ).map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
            )}
          </label>
        ))}
      </div>
    </Panel>
  )
}
