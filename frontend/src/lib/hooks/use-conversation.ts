'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { conversationsApi } from '@/lib/api/conversations'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { useTranslation } from '@/lib/hooks/use-translation'
import {
  ConversationAttachment,
  ConversationCitation,
  ConversationContextConfig,
  ConversationMessage,
  ConversationStreamEvent,
  ConversationToolCall,
  UpdateConversationRequest,
} from '@/lib/types/api'
import {
  useConversationMessages,
  useConversationSummary,
} from '@/lib/hooks/use-conversations'

let tempCounter = 0
function tempId(prefix: string) {
  tempCounter += 1
  return `temp-${prefix}-${Date.now()}-${tempCounter}`
}

interface StreamState {
  userTempId: string | null
  aiId: string | null
  sawUser: boolean
}

interface SendOptions {
  attachmentIds?: string[]
  contextConfig?: ConversationContextConfig
  /** Overrides the selected conversation, e.g. right after creating it. */
  sessionId?: string
}

function errorText(error: unknown) {
  const err = error as {
    response?: { data?: { detail?: string } }
    message?: string
  }
  return err.response?.data?.detail || err.message
}

export function useConversation(sessionId?: string | null) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()

  const [messages, setMessages] = useState<ConversationMessage[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  const streamingRef = useRef(false)
  const [pendingToolCall, setPendingToolCall] =
    useState<ConversationToolCall | null>(null)
  const [isDeciding, setIsDeciding] = useState(false)
  const [attachments, setAttachments] = useState<ConversationAttachment[]>([])
  const [suggestions, setSuggestions] = useState<string[]>([])
  const suggestionsSessionRef = useRef<string | null>(null)

  const conversationQuery = useConversationSummary(sessionId)
  const messagesQuery = useConversationMessages(sessionId)
  const loadedSessionRef = useRef<string | null>(null)

  // Load persisted messages on selection change, but never overwrite an
  // in-flight optimistic turn or a local turn that is newer than the cache.
  useEffect(() => {
    if (!sessionId) {
      loadedSessionRef.current = null
      suggestionsSessionRef.current = null
      setMessages([])
      setAttachments([])
      setPendingToolCall(null)
      setSuggestions([])
      return
    }
    if (streamingRef.current) return

    if (loadedSessionRef.current !== sessionId) {
      loadedSessionRef.current = sessionId
      setMessages(messagesQuery.data ?? [])
      setAttachments(
        (messagesQuery.data ?? []).flatMap((message) => message.attachments ?? [])
      )
      // Keep the suggestions produced by this session's just-created turn.
      if (suggestionsSessionRef.current !== sessionId) setSuggestions([])
      return
    }

    if (messagesQuery.data && messagesQuery.data.length >= messages.length) {
      setMessages(messagesQuery.data)
      const messageAttachments = messagesQuery.data.flatMap(
        (message) => message.attachments ?? []
      )
      if (messageAttachments.length > 0) setAttachments(messageAttachments)
    }
  }, [sessionId, messagesQuery.data, messages.length])

  const invalidate = useCallback(() => {
    if (!sessionId) return
    queryClient.invalidateQueries({ queryKey: ['conversations'] })
    queryClient.invalidateQueries({
      queryKey: QUERY_KEYS.conversation(sessionId),
    })
    queryClient.invalidateQueries({
      queryKey: QUERY_KEYS.conversationMessages(sessionId),
    })
  }, [queryClient, sessionId])

  const clearOptimistic = useCallback(() => {
    setMessages((prev) => prev.filter((message) => !message.id.startsWith('temp-')))
  }, [])

  const consumeStream = useCallback(
    async (
      stream: AsyncGenerator<ConversationStreamEvent, void, unknown>,
      state: StreamState
    ): Promise<{ paused: boolean }> => {
      const ensureAi = (): string => {
        if (state.aiId) return state.aiId
        state.aiId = tempId('ai')
        const id = state.aiId
        setMessages((prev) => [
          ...prev,
          {
            id,
            type: 'ai',
            content: '',
            status: 'complete',
            citations: [],
            attachments: [],
          },
        ])
        return id
      }

      for await (const event of stream) {
        switch (event.type) {
          case 'user_message': {
            state.sawUser = true
            const persistedId = event.id
            const optimisticId = state.userTempId
            setMessages((prev) =>
              prev.map((message) =>
                message.id === optimisticId
                  ? { ...message, id: persistedId, content: event.content }
                  : message
              )
            )
            state.userTempId = null
            break
          }
          case 'token': {
            const id = ensureAi()
            setMessages((prev) =>
              prev.map((message) =>
                message.id === id
                  ? { ...message, content: message.content + event.content }
                  : message
              )
            )
            break
          }
          case 'citations': {
            const citations: ConversationCitation[] = event.citations ?? []
            const id = ensureAi()
            setMessages((prev) =>
              prev.map((message) =>
                message.id === id ? { ...message, citations } : message
              )
            )
            break
          }
          case 'message_complete': {
            const id = ensureAi()
            const persistedId = event.id || id
            setMessages((prev) =>
              prev.map((message) =>
                message.id === id
                  ? {
                      ...message,
                      id: persistedId,
                      status: 'complete',
                      model: event.model ?? message.model,
                    }
                  : message
              )
            )
            state.aiId = persistedId
            break
          }
          case 'suggestions': {
            setSuggestions(event.suggestions ?? [])
            break
          }
          case 'tool_approval_required': {
            setPendingToolCall(event.tool_call)
            // Stop reading: the turn resumes from the decision endpoint.
            return { paused: true }
          }
          case 'vision_fallback': {
            toast.info(t('chat.visionFallback'))
            break
          }
          case 'tool_result': {
            // A tool result is not rendered as a message; the resumed model
            // stream (when present) follows immediately.
            break
          }
          case 'error': {
            throw new Error(event.message || t('common.error'))
          }
          case 'complete':
            return { paused: false }
          default:
            break
        }
      }
      return { paused: false }
    },
    [t]
  )

  const sendMessage = useCallback(
    async (
      content: string,
      options: SendOptions = {}
    ): Promise<boolean> => {
      const targetSession = options.sessionId ?? sessionId
      if (!targetSession || !content.trim()) return false

      const userTempId = tempId('human')
      const optimisticUser: ConversationMessage = {
        id: userTempId,
        type: 'human',
        content: content.trim(),
        status: 'complete',
        citations: [],
        attachments: [],
      }
      setMessages((prev) => [...prev, optimisticUser])
      suggestionsSessionRef.current = targetSession
      setSuggestions([])
      streamingRef.current = true
      setIsStreaming(true)

      try {
        const stream = conversationsApi.sendMessage(targetSession, {
          content: content.trim(),
          attachment_ids: options.attachmentIds ?? [],
          context_config: options.contextConfig,
        })
        await consumeStream(stream, {
          userTempId,
          aiId: null,
          sawUser: false,
        })
        if (targetSession !== sessionId) {
          queryClient.invalidateQueries({ queryKey: ['conversations'] })
          queryClient.invalidateQueries({
            queryKey: QUERY_KEYS.conversationMessages(targetSession),
          })
        } else {
          invalidate()
        }
        return true
      } catch (error) {
        console.error('Conversation send failed:', error)
        clearOptimistic()
        toast.error(
          getApiErrorMessage(
            errorText(error),
            (key) => t(key),
            'apiErrors.failedToSendMessage'
          )
        )
        return false
      } finally {
        streamingRef.current = false
        setIsStreaming(false)
      }
    },
    [
      sessionId,
      consumeStream,
      invalidate,
      clearOptimistic,
      queryClient,
      t,
    ]
  )

  const regenerate = useCallback(
    async (messageId: string, content?: string): Promise<boolean> => {
      if (!sessionId) return false

      setMessages((prev) => {
        const index = prev.findIndex((message) => message.id === messageId)
        if (index < 0) return prev
        const next = prev.slice(0, index + 1)
        if (content !== undefined) {
          next[index] = { ...next[index], content }
        }
        return next
      })
      suggestionsSessionRef.current = sessionId
      setSuggestions([])

      streamingRef.current = true
      setIsStreaming(true)
      try {
        await consumeStream(
          conversationsApi.regenerate(sessionId, {
            message_id: messageId,
            content,
          }),
          { userTempId: null, aiId: null, sawUser: false }
        )
        invalidate()
        return true
      } catch (error) {
        console.error('Conversation regeneration failed:', error)
        toast.error(
          getApiErrorMessage(
            errorText(error),
            (key) => t(key),
            'apiErrors.failedToSendMessage'
          )
        )
        return false
      } finally {
        streamingRef.current = false
        setIsStreaming(false)
      }
    },
    [sessionId, consumeStream, invalidate, t]
  )

  const resumeAfterDecision = useCallback(
    async (call: ConversationToolCall, approved: boolean) => {
      if (!sessionId) return
      const lastAi = [...messages]
        .reverse()
        .find((message) => message.type === 'ai')
      suggestionsSessionRef.current = sessionId
      setSuggestions([])
      setIsDeciding(true)
      streamingRef.current = true
      setIsStreaming(true)
      try {
        await consumeStream(
          conversationsApi.decideToolCall(sessionId, call.id, approved),
          { userTempId: null, aiId: lastAi?.id ?? null, sawUser: false }
        )
        setPendingToolCall(null)
        invalidate()
      } catch (error) {
        console.error('Tool decision failed:', error)
        toast.error(
          getApiErrorMessage(
            errorText(error),
            (key) => t(key),
            'apiErrors.failedToSendMessage'
          )
        )
      } finally {
        streamingRef.current = false
        setIsStreaming(false)
        setIsDeciding(false)
      }
    },
    [sessionId, messages, consumeStream, invalidate, t]
  )

  const approveToolCall = useCallback(
    (call: ConversationToolCall | null = pendingToolCall) => {
      if (!call) return
      return resumeAfterDecision(call, true)
    },
    [pendingToolCall, resumeAfterDecision]
  )

  const rejectToolCall = useCallback(
    (call: ConversationToolCall | null = pendingToolCall) => {
      if (!call) return
      return resumeAfterDecision(call, false)
    },
    [pendingToolCall, resumeAfterDecision]
  )

  const updateConversation = useCallback(
    async (data: UpdateConversationRequest) => {
      if (!sessionId) return undefined
      const updated = await conversationsApi.update(sessionId, data)
      queryClient.setQueryData(QUERY_KEYS.conversation(sessionId), updated)
      invalidate()
      return updated
    },
    [sessionId, queryClient, invalidate]
  )

  const addAttachment = useCallback((attachment: ConversationAttachment) => {
    setAttachments((prev) => {
      if (prev.some((item) => item.id === attachment.id)) return prev
      return [...prev, attachment]
    })
  }, [])

  const removeAttachment = useCallback((attachmentId: string) => {
    setAttachments((prev) => prev.filter((item) => item.id !== attachmentId))
  }, [])

  return {
    conversation: conversationQuery.data,
    isLoading: conversationQuery.isLoading || messagesQuery.isLoading,
    readOnly: !!conversationQuery.data?.shared,
    messages,
    attachments,
    suggestions,
    isStreaming,
    pendingToolCall,
    isDeciding,
    sendMessage,
    regenerate,
    approveToolCall,
    rejectToolCall,
    updateConversation,
    addAttachment,
    removeAttachment,
    refetch: invalidate,
  }
}
