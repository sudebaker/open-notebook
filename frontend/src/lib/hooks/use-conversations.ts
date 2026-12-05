'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  conversationsApi,
} from '@/lib/api/conversations'
import { QUERY_KEYS } from '@/lib/api/query-client'
import {
  CreateConversationRequest,
  ListConversationsParams,
  UpdateConversationRequest,
} from '@/lib/types/api'

export function useConversations(
  params?: ListConversationsParams,
  enabled = true
) {
  return useQuery({
    queryKey: QUERY_KEYS.conversations(params as Record<string, unknown> | undefined),
    queryFn: () => conversationsApi.list(params),
    enabled,
  })
}

export function useSharedConversations() {
  return useQuery({
    queryKey: QUERY_KEYS.sharedConversations,
    queryFn: () => conversationsApi.listShared(),
  })
}

export function useConversationSummary(id?: string | null) {
  return useQuery({
    queryKey: QUERY_KEYS.conversation(id ?? ''),
    queryFn: () => conversationsApi.get(id as string),
    enabled: !!id,
  })
}

export function useConversationMessages(id?: string | null) {
  return useQuery({
    queryKey: QUERY_KEYS.conversationMessages(id ?? ''),
    queryFn: () => conversationsApi.messages(id as string),
    enabled: !!id,
  })
}

export function useMcpTools(sessionId?: string | null, enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.conversationMcpTools(sessionId ?? ''),
    queryFn: () => conversationsApi.listMcpTools(sessionId ?? undefined),
    enabled,
  })
}

function invalidateConversation(
  queryClient: ReturnType<typeof useQueryClient>,
  id?: string
) {
  queryClient.invalidateQueries({ queryKey: ['conversations'] })
  if (id) {
    queryClient.invalidateQueries({ queryKey: QUERY_KEYS.conversation(id) })
    queryClient.invalidateQueries({
      queryKey: QUERY_KEYS.conversationMessages(id),
    })
  }
}

export function useCreateConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (data: CreateConversationRequest) => conversationsApi.create(data),
    onSuccess: (conversation) => {
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
      queryClient.setQueryData(
        QUERY_KEYS.conversation(conversation.id),
        conversation
      )
    },
  })
}

export function useUpdateConversation(id?: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (data: UpdateConversationRequest) =>
      conversationsApi.update(id as string, data),
    onSuccess: (conversation) => {
      invalidateConversation(queryClient, conversation.id)
    },
  })
}

export function useDeleteConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => conversationsApi.remove(id),
    onSuccess: (_, id) => {
      invalidateConversation(queryClient, id)
    },
  })
}

export function useShareConversation(id?: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (username: string) => conversationsApi.share(id as string, username),
    onSuccess: () => invalidateConversation(queryClient, id),
  })
}

export function useRevokeShare(id?: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (username: string) =>
      conversationsApi.revokeShare(id as string, username),
    onSuccess: () => invalidateConversation(queryClient, id),
  })
}

export function useExportConversation(id?: string) {
  return useMutation({
    mutationFn: () => conversationsApi.exportMarkdown(id as string),
  })
}
