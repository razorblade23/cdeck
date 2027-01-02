import { useState, type FormEvent } from 'react'
import { Icon } from '../icons'
import { useNarrowScreen } from '../layout'
import { Callout, Panel } from '../page'
import {
  useMergeMethods,
  useParallelSessionsAvailability,
  type Project,
} from './api'

import { AreasEditor } from './AreasEditor'
import { areasBody, areasChanged, draftsFromAreas, type AreaDraft } from './areas'
import { ColourField } from './ColourField'
import { projectColour } from './colour'
import { formContents, isUnsaved, savedContents } from './formContents'
import { entryNames } from './namedDrafts'
import { KindsEditor } from './KindsEditor'
import { draftsFromKinds, kindsBody, kindsChanged, type KindDraft } from './kinds'
import { methodChoice } from './merging'
import { ProjectDraftPanel } from './ProjectDraftPanel'
import { RenumberPanel } from './RenumberPanel'
import { useProjectDraftInForm } from './useProjectDraftInForm'
import { refusalPlace, refusedKey, type RefusalField } from './refusalPlace'
import { TracksEditor } from './TracksEditor'
import { draftsFromTracks, tracksBody, tracksChanged, type RuleDraft } from './tracksEditor'
import { useLeaveGuard } from '../workflows/useLeaveGuard'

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
  /** Only when editing, and only if they were changed: the Project's Tracks, whole. */
  tracks?: Project['tracks']
  /** Only when editing, and only if they were changed: the Project's Kinds, whole. */
  kinds?: ReturnType<typeof kindsBody>
  /** Only when editing, and only if they were changed: the Project's Areas, whole. */
  areas?: Project['areas']
  /** Only when editing, and only if it was changed: merge, squash or rebase. */
  merge_method?: string
  /** Only when editing, and only if it was changed: Let Runs merge without you. */
  merge_without_you?: boolean
  /** Only when editing, and only if it was changed: Wait for checks. */
  wait_for_checks?: boolean
}

type Props = {
  /** Existing Project when editing; omitted when creating. */
  project?: Project
  submitLabel: string
  pending: boolean
  error: string | null
  /** The body of the error, which may say which rule, Kind or Area it is about. */
  errorData?: Record<string, unknown>
  /** Lines near Save about what the last save did, if it needs saying. */
  notices?: string[]
  /**
   * Resolves to whether it was saved. `openedDraft` is the `created_at` of the Draft the lists
   * were opened from, if one was.
   */
  onSubmit: (values: ProjectFormValues, openedDraft: string | null) => Promise<boolean>
  /** The three lists were replaced by a Draft's: what was said of the old ones is out of date. */
  onListsReplaced?: () => void
  /** Drops what was typed, without asking. */
  onCancel?: () => void
  /** The addresses that keep the form on screen: see `useLeaveGuard`. */
  keptAt?: (path: string) => boolean
}

export function ProjectForm({ project, submitLabel, pending, error, errorData, notices = [], onSubmit, onListsReplaced, onCancel, keptAt }: Props) {
  // What the form opened with, and then what it last saved.
  const [start, setStart] = useState(() => savedContents(project))
  const [name, setName] = useState(start.name)
  const [workingDir, setWorkingDir] = useState(start.workingDir)
  const [githubRepo, setGithubRepo] = useState(start.githubRepo)
  const [parallelSessions, setParallelSessions] = useState(start.parallelSessions)
  const [mergeMethod, setMergeMethod] = useState(start.mergeMethod)
  const [mergeWithoutYou, setMergeWithoutYou] = useState(start.mergeWithoutYou)
  const [waitForChecks, setWaitForChecks] = useState(start.waitForChecks)
  const [triagePick, setTriagePick] = useState(start.triageWorkflow)
  const [kinds, setKinds] = useState<KindDraft[]>(draftsFromKinds(project?.kinds ?? []))
  const [areas, setAreas] = useState<AreaDraft[]>(draftsFromAreas(project?.areas ?? []))
  const [rules, setRules] = useState<RuleDraft[]>(draftsFromTracks(project?.tracks ?? []))
  // The colour the form opened with; one never chosen stays automatic unless it is changed here.
  const openedColour = project ? projectColour(project) : ''
  const [colour, setColour] = useState(start.colour)
  const narrow = useNarrowScreen()

  const contents = formContents({
    name,
    workingDir,
    githubRepo,
    colour,
    parallelSessions,
    mergeMethod,
    mergeWithoutYou,
    waitForChecks,
    triageWorkflow: triagePick,
    kinds,
    areas,
    rules,
  })
  useLeaveGuard(isUnsaved(contents, start, project), undefined, keptAt)

  // The repo being given up on save, if any. Capitalisation alone is not a change.
  const oldRepo = project?.github_repo
  const droppedRepo =
    oldRepo && oldRepo.toLowerCase() !== githubRepo.trim().toLowerCase() ? oldRepo : null

  // The keys of the lists as they were sent, so that a refusal's place still finds its item.
  const [sent, setSent] = useState({
    tracks: [] as number[],
    kinds: [] as number[],
    areas: [] as number[],
  })
  const refusal = refusalPlace(errorData)
  const keysNow = {
    tracks: rules.map((r) => r.key),
    kinds: kinds.map((k) => k.key),
    areas: areas.map((a) => a.key),
  }
  const refusedAt = (field: RefusalField) => {
    const key = refusedKey(refusal, field, sent[field], keysNow[field])
    return key !== null && error ? { key, message: error } : null
  }
  const refusedKindRow = refusedAt('kinds')
  const refusedAreaRow = refusedAt('areas')
  const refusedTrackRow = refusedAt('tracks')
  const placed = [refusedKindRow, refusedAreaRow, refusedTrackRow].some((row) => row !== null)

  const draft = useProjectDraftInForm(project, { kinds, areas, rules }, (lists) => {
    setKinds(lists.kinds)
    setAreas(lists.areas)
    setRules(lists.rules)
    onListsReplaced?.()
  })

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setSent(keysNow)
    const openedDraft = draft.opened?.draft.created_at ?? null
    const saved = await onSubmit({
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
      tracks: project && tracksChanged(rules, project.tracks) ? tracksBody(rules) : undefined,
      kinds: project && kindsChanged(kinds, project.kinds) ? kindsBody(kinds) : undefined,
      areas: project && areasChanged(areas, project.areas) ? areasBody(areas) : undefined,
    }, openedDraft)
    if (!saved) return
    setStart(contents) // as sent: what you typed while it was saving is still unsaved
    if (openedDraft !== null) draft.saved(openedDraft)
  }

  return (
    <form onSubmit={handleSubmit} className={narrow ? 'page-form fits-phone' : 'page-form'}>
      {project && <ProjectDraftPanel project={project} draft={draft} saving={pending} />}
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
      {project && <KindsEditor kinds={kinds} onChange={setKinds} refused={refusedKindRow} />}
      {project && <AreasEditor areas={areas} onChange={setAreas} refused={refusedAreaRow} />}
      {project && (
        <TracksEditor
          project={project}
          triage={triagePick}
          onTriage={setTriagePick}
          rules={rules}
          onChange={setRules}
          mergeOn={mergeWithoutYou}
          refused={refusedTrackRow}
          kindNames={entryNames(kinds)}
          areaNames={entryNames(areas)}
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
      {project && <RenumberPanel projectId={project.id} />}
      {error && !placed && (
        <Callout tone="danger" role="alert">
          {error}
        </Callout>
      )}
      {notices.map((notice) => (
        <Callout key={notice} tone="warning" role="status">
          {notice}
        </Callout>
      ))}
      <div className="form-actions">
        <button type="submit" data-variant="primary" disabled={pending || draft.opening}>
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
          Unavailable: this Project has no GitHub repo, so a Run can&apos;t merge and no merge method
          applies. You can still Merge a Task&apos;s branch yourself. For these settings, give the
          Project a GitHub repo above, save, and come back.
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
          read can reach the default branch. A Workflow needs a Merge step for this to do anything,
          and the Task&apos;s Track must say May merge without you.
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
