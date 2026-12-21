import { useMemo, useState } from 'react'
import { ProblemText } from '../workflows/ProblemText'
import { WarningList } from '../workflows/WarningList'
import { mayLeave } from '../leaveGuard'
import { STAY, useBackToClose } from '../navigation'
import { placeError } from '../workflows/errorPlace'
import {
  useSaveWorkflowFile,
  useStepFacts,
  useWorkflowCheck,
  useWorkflowFile,
} from '../workflows/fileApi'
import type { WorkflowFile } from '../workflows/fileRequests'
import { NEWER_DRAFT_NOTICE } from '../workflows/draftSave'
import { saveRefusal, type SaveConsent, type SaveRefusal } from '../workflows/saveRefusal'
import { guardOffered } from '../workflows/guardEdits'
import { addStep, insertPattern } from '../workflows/stepOps'
import { isLast, type Path, readStepTree, stepAt, stepById } from '../workflows/stepTree'
import { useLeaveGuard } from '../workflows/useLeaveGuard'
import type { WorkflowDraft } from '../workflows/api'
import { DraftSummary } from './DraftSummary'
import { FileActions } from './FileActions'
import { WideningList } from './Refusals'
import { SettingsPanel } from './SettingsPanel'
import type { Reshape } from './StepActions'
import { connectionsOf } from '../workflows/connections'
import { stepsUsing } from '../workflows/usedBy'
import { StepPanel } from './StepPanel'
import { StepTree } from './StepTree'

/** One Workflow file opened from the Workflows tab, to edit and save. */
export function WorkflowEditor({
  id,
  draft = null,
  onOpen,
  onClose,
}: {
  id: string
  /** A Draft of the file to open as unsaved changes, with its summary above the tree. */
  draft?: WorkflowDraft | null
  /** Show another file instead, as after a rename. */
  onOpen: (id: string) => void
  onClose: () => void
}) {
  // A Draft of a file that is not there is saved as a new file: there is nothing to read.
  const newFile = draft?.is_new === true
  const file = useWorkflowFile(id, !newFile)
  const shown: WorkflowFile | undefined = file.data ?? (newFile ? notYetFile(id) : undefined)
  // Each reload begins the draft afresh.
  const [reading, setReading] = useState(0)
  const leave = () => {
    if (!mayLeave()) return STAY
    onClose()
  }
  useBackToClose(leave)

  return (
    <section className="workflow-editor" aria-label="Workflow editor">
      <div className="workflow-editor-head">
        <button onClick={leave}>← All Workflows</button>
        {/* As saved, so that both change only with a save. */}
        <div className="workflow-editor-title">
          <h2 className="workflow-editor-name">{shown?.name || id}</h2>
          {shown && <small className="workflow-file-name">{shown.file_name}</small>}
        </div>
      </div>
      {shown ? (
        <Draft
          key={reading}
          file={shown}
          // A new file exists once it is saved; a reload reads it then.
          exists={!newFile || file.data !== undefined}
          // Only as first read: a reload brings the file as it is, to start from.
          draft={reading === 0 ? draft : null}
          onOpen={onOpen}
          onClose={onClose}
          onReload={async () => {
            await file.refetch({ throwOnError: true })
            setReading((n) => n + 1)
          }}
        />
      ) : file.error ? (
        <p className="workflows-status" role="alert">
          {file.error.message}
        </p>
      ) : (
        <p className="workflows-status">Reading…</p>
      )}
    </section>
  )
}

/** What a new file's Draft opens as: an empty file, which the first save makes. */
function notYetFile(id: string): WorkflowFile {
  return {
    id,
    file_name: `${id}.yaml`,
    name: null,
    version: '',
    text: '',
    error: null,
    unsaveable_reason: null,
  }
}

type View = 'tree' | 'yaml'

const VIEWS: { key: View; label: string }[] = [
  { key: 'tree', label: 'Tree' },
  { key: 'yaml', label: 'YAML' },
]

/** The text as you have it, against the file as it was last read or saved. */
function Draft({
  file,
  exists: existsAtOpen,
  draft,
  onOpen,
  onClose,
  onReload,
}: {
  file: WorkflowFile
  /** The file is on disk; false for a new file's Draft before its first save. */
  exists: boolean
  draft: WorkflowDraft | null
  onOpen: (id: string) => void
  onClose: () => void
  onReload: () => Promise<void>
}) {
  const [saved, setSaved] = useState({ text: file.text ?? '', version: file.version })
  // An opened Draft's text is unsaved changes to the file as it is: Save is what writes it.
  const [text, setText] = useState(draft?.text ?? saved.text)
  const [refusal, setRefusal] = useState<SaveRefusal | null>(null)
  const [exists, setExists] = useState(existsAtOpen)
  // The Draft waiting to be discarded by a save: none once it has been.
  const [pending, setPending] = useState(draft)
  const [leftover, setLeftover] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const editable = file.unsaveable_reason === null
  const reading = useMemo(() => readStepTree(text), [text])
  // A file the tree can't show opens as YAML, and stays there until you ask for the tree.
  const [chosen, setChosen] = useState<View>(() => (reading.tree ? 'tree' : 'yaml'))
  const view: View = reading.tree ? chosen : 'yaml'
  // The Step open to be edited, by where it stands in the file.
  const [openPath, setOpenPath] = useState<Path | null>(null)
  const openStep =
    view === 'tree' && reading.tree && openPath ? stepAt(reading.tree, openPath) : null
  const [settingsOpen, setSettingsOpen] = useState(false)
  const dirty = text !== saved.text
  useLeaveGuard(dirty)
  const check = useWorkflowCheck(file.id, text, editable)
  const save = useSaveWorkflowFile(file.id, { exists, draft: pending?.created_at ?? null })
  const { sentences, reads, usedBy } = useStepFacts(check.data)
  const error = check.data ? check.data.error : file.error
  // In the tree, an error about a Step is shown on its card; any other stays at the top.
  const placed =
    view === 'tree' && reading.tree && check.data?.error
      ? placeError(reading.tree, check.data.error, check.data.location)
      : null

  // What the line under the file's buttons says of the check, for its colour.
  const checkState = check.error
    ? 'unchecked'
    : placed?.step || error
      ? 'invalid'
      : check.checking
        ? 'checking'
        : 'valid'

  const change = (changed: string) => {
    setText(changed)
    setRefusal(null)
  }

  /** A change to the Steps themselves, after which another Step may be the one to have open. */
  const reshape: Reshape = (shaped) => {
    if (shaped.text !== null) {
      change(shaped.text)
      setSettingsOpen(false)
      setOpenPath(shaped.open)
    }
    return shaped.reason
  }

  const send = (consent: SaveConsent) => {
    setRefusal(null)
    save.mutate(
      { text, version: saved.version, ...consent },
      {
        onSuccess: ({ written, discardFailure, newerDraft }) => {
          setSaved({ text, version: written.version })
          setExists(true)
          // Kept where it could not be discarded, to try again with the next save.
          if (discardFailure === null) setPending(null)
          setLeftover(discardFailure)
          setNotice(newerDraft ? NEWER_DRAFT_NOTICE : null)
        },
        onError: (failure) => setRefusal(saveRefusal(failure, consent)),
      },
    )
  }

  const reload = () => {
    if (dirty && !window.confirm('Reload the file and lose your changes?')) return
    onReload().catch((failure) => setRefusal(saveRefusal(failure, {})))
  }

  return (
    <>
      {exists && (
        <FileActions
          file={file}
          version={saved.version}
          dirty={dirty}
          disabled={save.isPending}
          onOpen={onOpen}
          onClose={onClose}
          onReload={reload}
        />
      )}
      {!editable && <p role="alert">{file.unsaveable_reason}</p>}
      {editable && (
        <div aria-live="polite">
          <div
            className="workflow-check"
            data-state={checkState}
          >
            {check.error ? (
              <span className="warning">Couldn't check: {check.error.message}</span>
            ) : placed?.step ? (
              <span className="workflow-problem">
                Not valid: see the Step <code>{placed.step.id}</code> below.
              </span>
            ) : error ? (
              <span className="workflow-problem">
                <ProblemText message={error} />
              </span>
            ) : (
              <span className="muted">{check.checking ? 'Checking…' : 'Valid'}</span>
            )}
          </div>
          <WarningList warnings={check.data?.warnings ?? []} />
        </div>
      )}
      {file.text !== null && (
        <>
          {pending && <DraftSummary draft={pending} />}
          <div className="workflow-toolbar">
            <div role="tablist" aria-label="View" className="tab-bar segmented workflow-views">
              {VIEWS.map((v) => (
                <button
                  key={v.key}
                  role="tab"
                  aria-selected={view === v.key}
                  disabled={v.key === 'tree' && !reading.tree}
                  onClick={() => {
                    setOpenPath(null)
                    setSettingsOpen(false)
                    setChosen(v.key)
                  }}
                >
                  {v.label}
                </button>
              ))}
            </div>
            {view === 'tree' && editable && (
              <button
                type="button"
                className="workflow-settings"
                aria-expanded={settingsOpen}
                onClick={() => {
                  setOpenPath(null)
                  setSettingsOpen(true)
                }}
              >
                Settings and Grants
              </button>
            )}
          </div>
          {reading.reason !== null && (
            <p className="workflow-check muted">No tree view: {reading.reason}</p>
          )}
          {view === 'tree' && reading.tree && (
            <StepTree
              list={reading.tree}
              placed={placed}
              sentences={sentences}
              reads={reads}
              connections={connectionsOf(openStep?.id ?? null, reads, usedBy)}
              opening={
                editable
                  ? {
                      open: openStep,
                      find: (id) => stepById(reading.tree, id),
                      onOpen: (step) => {
                        setSettingsOpen(false)
                        setOpenPath(step.path)
                      },
                      onAdd: (list, kind) =>
                        reshape(addStep(text, list.path, list.steps.length, kind)),
                      onAddPattern: (list, pattern) =>
                        reshape(insertPattern(text, list.path, list.steps.length, pattern)),
                      readOnly: save.isPending,
                      version2: guardOffered(text),
                    }
                  : undefined
              }
            />
          )}
          {view === 'tree' && settingsOpen && (
            <SettingsPanel
              source={{
                text,
                change,
                readOnly: save.isPending,
                // One about a Step is not about anything in the settings.
                error: placed && !placed.step ? placed : null,
              }}
              onClose={() => setSettingsOpen(false)}
            />
          )}
          {openStep && (
            <StepPanel
              step={openStep}
              source={{
                text,
                change,
                readOnly: save.isPending,
                error: placed?.step === openStep ? placed : null,
              }}
              last={isLast(reading.tree!, openStep.path)}
              reshape={reshape}
              usedBy={stepsUsing(reading.tree!, usedBy, openStep.id)}
              reading={{ reads }}
              onOpenStep={(step) => setOpenPath(step.path)}
              onClose={() => setOpenPath(null)}
            />
          )}
        </>
      )}
      {file.text !== null && (
        // Hidden rather than removed, which keeps its undo history and where you had scrolled to.
        <textarea
          hidden={view !== 'yaml'}
          className="workflow-source"
          aria-label={`YAML of ${file.file_name}`}
          value={text}
          readOnly={!editable || save.isPending}
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          autoCorrect="off"
          onChange={(e) => change(e.target.value)}
        />
      )}
      {refusal && (
        <div className="run-stack" role="alert">
          <span className="workflow-problem">
            <ProblemText
              message={
                refusal.kind === 'invalid' || refusal.kind === 'widening'
                  ? `Not saved: ${refusal.message}`
                  : refusal.message
              }
            />
          </span>
          {refusal.changes && <WideningList changes={refusal.changes} />}
          <div className="run-row">
            {refusal.kind === 'changed' && <button onClick={reload}>Reload</button>}
            {refusal.retry && (
              <button data-variant="danger" onClick={() => send(refusal.retry!)}>
                {refusal.kind === 'changed'
                  ? 'Overwrite'
                  : refusal.kind === 'widening'
                    ? 'Confirm and save'
                    : 'Save anyway'}
              </button>
            )}
          </div>
        </div>
      )}
      {editable && (
        <div className="workflow-save" data-dirty={dirty || undefined}>
          <button
            data-variant="primary"
            disabled={!dirty || save.isPending}
            onClick={() => send({})}
          >
            {save.isPending ? 'Saving…' : 'Save'}
          </button>
          <span className="muted">{dirty ? 'Unsaved changes' : save.isSuccess ? 'Saved' : ''}</span>
        </div>
      )}
      {notice && <p className="muted" role="status">{notice}</p>}
      {leftover && (
        <p className="warning" role="alert">
          Saved, but the Draft could not be discarded: {leftover}
        </p>
      )}
    </>
  )
}
