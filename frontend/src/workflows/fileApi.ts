/**
 * The queries behind editing one Workflow file. None of them is read again behind your back, so
 * that what is on disk never takes the place of what you are typing.
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import {
  createWorkflowFile,
  discardWorkflowDraft,
  FILE_KEY,
  getWorkflowFile,
  getWorkflowPatterns,
  getWorkflowSchema,
  saveWorkflowFile,
  validateWorkflowText,
  type WorkflowCheck,
  type WorkflowFile,
} from './fileRequests'
import { lastAnswer, type StepFacts } from './stepCard'
import { type DraftSaved, saveThenDiscard } from './draftSave'
import type { SaveConsent } from './saveRefusal'

// How long the text is left alone before it is checked.
const SETTLE_MS = 400

/** A Workflow file's text and version, read once as it is opened. */
export function useWorkflowFile(id: string, enabled = true) {
  return useQuery({
    queryKey: [FILE_KEY, 'read', id],
    queryFn: () => getWorkflowFile(id),
    enabled,
    // Not even invalidating every query reads it again; `refetch` does.
    staleTime: 'static',
    refetchInterval: false,
    gcTime: 0,
    retry: false,
    networkMode: 'always', // as for a save: a **Reload** offline fails and says so
  })
}

/** The Workflow schema, which says what each kind of Step is for; it changes with cdeck only. */
export function useWorkflowSchema() {
  return useQuery({
    queryKey: [FILE_KEY, 'schema'],
    queryFn: getWorkflowSchema,
    staleTime: 'static',
    refetchInterval: false,
  })
}

/** The Patterns, which Add Step offers beside the kinds; they change with cdeck only. */
export function useWorkflowPatterns() {
  return useQuery({
    queryKey: [FILE_KEY, 'patterns'],
    queryFn: getWorkflowPatterns,
    staleTime: 'static',
    refetchInterval: false,
  })
}

/**
 * What is wrong with unsaved text, checked once the typing pauses. `checking` is true while
 * what is given is of earlier text.
 */
export function useWorkflowCheck(id: string, text: string, enabled: boolean) {
  const [settled, setSettled] = useState(text)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(text), SETTLE_MS)
    return () => window.clearTimeout(timer)
  }, [text])
  const check = useQuery({
    queryKey: [FILE_KEY, 'check', id, settled],
    queryFn: () => validateWorkflowText(id, settled),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 'static',
    refetchInterval: false,
    gcTime: 0,
    retry: false,
  })
  return {
    data: check.data,
    error: check.error,
    checking: enabled && (settled !== text || check.isFetching),
  }
}

/** What the latest check that found the text valid said of each Step, kept while another runs or fails. */
export function useStepFacts(answer: WorkflowCheck | undefined): StepFacts {
  const [shown, setShown] = useState<{ answer: WorkflowCheck | undefined; facts: StepFacts }>({
    answer: undefined,
    facts: { sentences: {}, reads: {}, usedBy: {} },
  })
  if (answer !== shown.answer) {
    const { facts } = shown
    setShown({
      answer,
      facts: {
        sentences: lastAnswer(facts.sentences, answer, (a) => a.sentences),
        reads: lastAnswer(facts.reads, answer, (a) => a.reads),
        usedBy: lastAnswer(facts.usedBy, answer, (a) => a.used_by),
      },
    })
  }
  return shown.facts
}

/**
 * Save a Workflow file, giving it as it is then. A file that is not there yet (a new file's Draft
 * opened) is made, with the same checks. With `draft`, the `created_at` of the opened Draft, that
 * Draft is discarded once the save has succeeded (a newer one is kept), and never when it is refused.
 */
export function useSaveWorkflowFile(
  id: string,
  opened: { exists: boolean; draft: string | null },
) {
  const queryClient = useQueryClient()
  return useMutation({
    // Offline it fails and says so, rather than wait: the question it answers can't be closed.
    networkMode: 'always',
    mutationFn: (
      vars: { text: string; version: string } & SaveConsent,
    ): Promise<DraftSaved<WorkflowFile>> => {
      const write = () =>
        opened.exists
          ? saveWorkflowFile(id, vars)
          : createWorkflowFile({
              id,
              projects: [],
              text: vars.text,
              confirm_widening: vars.confirm_widening ?? false,
              save_anyway: vars.save_anyway ?? false,
            })
      return opened.draft !== null
        ? saveThenDiscard(write, () => discardWorkflowDraft(id, opened.draft ?? undefined))
        : write().then((written) => ({ written, discardFailure: null, newerDraft: false }))
    },
    onSuccess: ({ written }) => queryClient.setQueryData([FILE_KEY, 'read', id], written),
  })
}
