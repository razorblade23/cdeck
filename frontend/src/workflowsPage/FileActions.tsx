import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError } from '../api/client'
import {
  deleteWorkflowFile,
  duplicateWorkflowFile,
  renameWorkflowFile,
  type WorkflowFile,
} from '../workflows/fileRequests'
import { FileNameDialog } from './FileDialogs'

/**
 * Rename, duplicate and delete the file open in the editor. Each takes you away from the text
 * you have, so with unsaved changes you are asked first.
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
  /** The version last read or saved, which a rename or a deletion must give back. */
  version: string
  dirty: boolean
  disabled: boolean
  onOpen: (id: string) => void
  onClose: () => void
  onReload: () => void
}) {
  const [asking, setAsking] = useState<'rename' | 'duplicate' | null>(null)
  const remove = useMutation({
    mutationFn: () => deleteWorkflowFile(file.id, version),
    onSuccess: onClose,
  })
  const extension = file.file_name.slice(file.id.length)
  const mayDiscard = () => !dirty || window.confirm('Lose your unsaved changes?')

  return (
    <>
      <div className="run-row">
        <button disabled={disabled} onClick={() => setAsking('rename')}>
          Rename
        </button>
        {file.text !== null && (
          <button disabled={disabled} onClick={() => setAsking('duplicate')}>
            Duplicate
          </button>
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
        <div className="run-stack" role="alert">
          <span className="workflow-problem">{remove.error.message}</span>
          {remove.error instanceof ApiError && remove.error.reason === 'file_changed' && (
            <div className="run-row">
              <button
                onClick={() => {
                  remove.reset()
                  onReload()
                }}
              >
                Reload
              </button>
            </div>
          )}
        </div>
      )}
      {asking === 'rename' && (
        <FileNameDialog
          title={`Rename ${file.file_name}`}
          submitLabel="Rename"
          initial={file.id}
          current={file.id}
          extension={extension}
          note="Renaming changes the Workflow's id. Runs already begun are not affected."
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
          note="The file is copied as it is saved. The copy's Trigger, if it has one, is switched off."
          confirm={mayDiscard}
          run={(name) => duplicateWorkflowFile(file.id, name)}
          onDone={onOpen}
          onReload={onReload}
          onCancel={() => setAsking(null)}
        />
      )}
    </>
  )
}
