/**
 * The queries behind editing one Workflow file. None of them is read again behind your back, so
 * that what is on disk never takes the place of what you are typing.
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import {
  getWorkflowFile,
  saveWorkflowFile,
  validateWorkflowText,
  type WorkflowFile,
} from './fileRequests'
import type { SaveConsent } from './saveRefusal'

/** Queries under this key are not read again when the server says something changed. */
export const FILE_KEY = 'workflow-file'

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
