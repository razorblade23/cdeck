import type { components } from '../api/schema'

/** What Publishing a Local Task would send, as the backend reports it. */
export type PublishPreview = components['schemas']['PublishPreview']

/** Whether an error is the refusal that says the Task or GitHub changed since the preview. */
export function previewOutdated(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    (error as { status?: unknown }).status === 409 &&
    (error as { reason?: unknown }).reason === 'preview_outdated'
  )
}

/** What in the preview to look at twice, each as a sentence; empty when there is nothing. */
export function publishWarnings(preview: PublishPreview): string[] {
  const warnings: string[] = []
  if (preview.mentions.length > 0) {
    warnings.push(
      `Would notify people or groups on GitHub: ${preview.mentions.join(', ')}. ` +
        'Edit the Task first if you do not want that.',
    )
  }
  if (preview.task_references.length > 0) {
    warnings.push(
      `${preview.task_references.join(', ')} mean nothing on GitHub, where only #42 refers to an Issue.`,
    )
  }
  if (preview.existing_issue_number !== null) {
    warnings.push(
      `Issue #${preview.existing_issue_number} was already made from this Task by an earlier try. ` +
        'Publishing links it and sends nothing; its text replaces the Task’s.',
    )
  }
  return warnings
}

