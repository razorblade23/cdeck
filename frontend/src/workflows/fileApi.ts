/**
 * The queries behind editing one Workflow file. None of them is read again behind your back, so
 * that what is on disk never takes the place of what you are typing.
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import {
  FILE_KEY,
  getWorkflowFile,
  getWorkflowSchema,
  saveWorkflowFile,
  validateWorkflowText,
  type WorkflowCheck,
  type WorkflowFile,
} from './fileRequests'
import { lastSentences, type Sentences } from './stepCard'
import { lastUsedBy, type UsedBy } from './usedBy'
import type { SaveConsent } from './saveRefusal'

// How long the text is left alone before it is checked.
const SETTLE_MS = 400

/** A Workflow file's text and version, read once as it is opened. */
export function useWorkflowFile(id: string) {
  return useQuery({
    queryKey: [FILE_KEY, 'read', id],
    queryFn: () => getWorkflowFile(id),
    // Not even invalidating every query reads it again; `refetch` does.
    staleTime: 'static',
    refetchInterval: false,
    gcTime: 0,
    retry: false,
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

/** The sentences of the latest check that found the text valid, kept while another runs or fails. */
export function useSentences(answer: WorkflowCheck | undefined): Sentences {
  const [shown, setShown] = useState<{ answer: WorkflowCheck | undefined; sentences: Sentences }>({
    answer: undefined,
    sentences: {},
  })
  if (answer !== shown.answer) {
    setShown({ answer, sentences: lastSentences(shown.sentences, answer) })
  }
  return shown.sentences
}

/** Which Steps read each Step, from the latest check, kept while another runs or fails. */
export function useUsedBy(answer: WorkflowCheck | undefined): UsedBy {
  const [shown, setShown] = useState<{ answer: WorkflowCheck | undefined; usedBy: UsedBy }>({
    answer: undefined,
    usedBy: {},
  })
  if (answer !== shown.answer) {
    setShown({ answer, usedBy: lastUsedBy(shown.usedBy, answer) })
  }
  return shown.usedBy
}

/** Save a Workflow file, giving it as it is then. */
export function useSaveWorkflowFile(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: { text: string; version: string } & SaveConsent) =>
      saveWorkflowFile(id, vars),
    onSuccess: (written: WorkflowFile) =>
      queryClient.setQueryData([FILE_KEY, 'read', id], written),
  })
}
