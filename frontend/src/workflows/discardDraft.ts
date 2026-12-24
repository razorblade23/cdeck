// The `.ts` extension lets node's test runner load this file.
import type { QueryClient } from '@tanstack/react-query'
import { discardWorkflowDraft } from './fileRequests.ts'

/** The Draft to discard: the file it is of, and the `created_at` of the revision that was shown. */
export type DraftDiscard = { fileId: string; submitted: string }

export const discardDraftMutation = (queryClient: QueryClient) => ({
  mutationFn: ({ fileId, submitted }: DraftDiscard) => discardWorkflowDraft(fileId, submitted),
  // After a refusal too: it is what brings the newer Draft into view.
  onSettled: () => queryClient.invalidateQueries({ queryKey: ['workflow-drafts'] }),
})
