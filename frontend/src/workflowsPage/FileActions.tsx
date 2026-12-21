import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import {
  deleteWorkflowFile,
  duplicateWorkflowFile,
  renameWorkflowFile,
  type WorkflowFile,
} from '../workflows/fileRequests'
import { CopyToProjectDialog, FileNameDialog } from './FileDialogs'
import { FileRefusal } from './Refusals'

/**
 * Rename, duplicate, copy to a Project and delete the file open in the editor. Each takes you away
 * from the text you have, so with unsaved changes you are asked first.
 */
export function FileActions({
  file,
  version,
  dirty,
  disabled,
  onOpen,
  onClose,
  onReload,
}: {
  file: WorkflowFile
  /** The version last read or saved, to give back to rename, delete or copy to a Project. */
  version: string
  dirty: boolean
  disabled: boolean
  onOpen: (id: string) => void
  onClose: () => void
  onReload: () => void
}) {
  const [asking, setAsking] = useState<'rename' | 'duplicate' | 'copy' | null>(null)
  const remove = useMutation({
    mutationFn: () => deleteWorkflowFile(file.id, version),
    onSuccess: onClose,
  })
  const extension = file.file_name.slice(file.id.length)
  const mayDiscard = () => !dirty || window.confirm('Lose your unsaved changes?')

  return (
    <>
      <div className="run-row workflow-file-actions">
        <button disabled={disabled} onClick={() => setAsking('rename')}>
          Rename
        </button>
        {file.text !== null && (
          <>
            <button disabled={disabled} onClick={() => setAsking('duplicate')}>
              Duplicate
            </button>
            <button disabled={disabled} onClick={() => setAsking('copy')}>
              Copy to Project…
            </button>
          </>
        )}
        <button
          data-variant="danger"
          disabled={disabled || remove.isPending}
          onClick={() => {
            const lost = dirty ? ' Your unsaved changes are lost too.' : ''
            if (window.confirm(`Delete ${file.file_name}?${lost}`)) remove.mutate()
          }}
        >
          Delete
        </button>
      </div>
      {remove.error && (
        <FileRefusal
          error={remove.error}
          onReload={() => {
            remove.reset()
            onReload()
          }}
        />
      )}
      {asking === 'rename' && (
        <FileNameDialog
          title={`Rename ${file.file_name}`}
          submitLabel="Rename"
          initial={file.id}
          current={file.id}
          extension={extension}
          note="Renaming changes the Workflow's id. Its name, where that was the old id, changes with it; any other name is changed under Settings and Grants. Runs already begun are not affected."
          confirm={mayDiscard}
          run={(name) => renameWorkflowFile(file.id, { new_id: name, version })}
          onDone={onOpen}
          onReload={onReload}
          onCancel={() => setAsking(null)}
        />
      )}
      {asking === 'duplicate' && (
        <FileNameDialog
          title={`Duplicate ${file.file_name}`}
          submitLabel="Duplicate"
          initial={`${file.id}-copy`}
          current={file.id}
          extension={extension}
          note="The file is copied as it is saved. The copy's name is set to its new id, and its Trigger, if it has one, is switched off."
          confirm={mayDiscard}
          run={(name) => duplicateWorkflowFile(file.id, { new_id: name })}
          onDone={onOpen}
          onReload={onReload}
          onCancel={() => setAsking(null)}
        />
      )}
      {asking === 'copy' && (
        <CopyToProjectDialog
          file={file}
          version={version}
          dirty={dirty}
          confirm={mayDiscard}
          onDone={onOpen}
          onReload={onReload}
          onCancel={() => setAsking(null)}
        />
      )}
    </>
  )
}
