import apiClient from './client'
import { getAuthToken } from '@/lib/auth-token'
import {
  Conversation,
  ConversationAttachment,
  ConversationMessage,
  ConversationShareResult,
  ConversationStreamEvent,
  CreateConversationRequest,
  ExplainSelectionRequest,
  ExplainSelectionResponse,
  ListConversationsParams,
  McpToolDefinition,
  RegenerateConversationRequest,
  SendConversationMessageRequest,
  UpdateConversationRequest,
} from '@/lib/types/api'

const BASE_PATH = '/api/conversations'

/**
 * Parse the conversation SSE stream into the event union the backend emits.
 * Exported so tests and other consumers can feed any ReadableStream through
 * the exact same parser.
 */
export async function* parseConversationStream(
  stream: ReadableStream<Uint8Array>
): AsyncGenerator<ConversationStreamEvent, void, unknown> {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split(/\r?\n/)
      buffer = lines.pop() ?? ''

      for (const line of lines) {
        if (!line.startsWith('data:')) continue
        const payload = line.slice(5).trim()
        if (!payload) continue
        try {
          yield JSON.parse(payload) as ConversationStreamEvent
        } catch {
          // Ignore malformed keep-alive/partial frames; the next full frame
          // still arrives on its own line.
        }
      }
    }

    if (buffer.startsWith('data:')) {
      const payload = buffer.slice(5).trim()
      if (payload) {
        try {
          yield JSON.parse(payload) as ConversationStreamEvent
        } catch {
          // ignore trailing malformed frame
        }
      }
    }
  } finally {
    reader.releaseLock()
  }
}

async function openStream(
  path: string,
  body: unknown
): Promise<ReadableStream<Uint8Array>> {
  const token = getAuthToken()
  const response = await fetch(`${BASE_PATH}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    throw new Error(`HTTP error! status: ${response.status}`)
  }
  if (!response.body) {
    throw new Error('No response body')
  }
  return response.body
}

export const conversationsApi = {
  list: async (params?: ListConversationsParams) => {
    const response = await apiClient.get<Conversation[]>('/conversations', { params })
    return response.data
  },

  listShared: async () => {
    const response = await apiClient.get<Conversation[]>('/conversations/shared')
    return response.data
  },

  create: async (data: CreateConversationRequest) => {
    const response = await apiClient.post<Conversation>('/conversations', data)
    return response.data
  },

  get: async (id: string) => {
    const response = await apiClient.get<Conversation>(`/conversations/${id}`)
    return response.data
  },

  update: async (id: string, data: UpdateConversationRequest) => {
    const response = await apiClient.patch<Conversation>(`/conversations/${id}`, data)
    return response.data
  },

  remove: async (id: string) => {
    await apiClient.delete(`/conversations/${id}`)
  },

  messages: async (id: string) => {
    const response = await apiClient.get<ConversationMessage[]>(
      `/conversations/${id}/messages`
    )
    return response.data
  },

  /** POST /conversations/{id}/messages — yields the SSE event union. */
  sendMessage: async function* (
    id: string,
    data: SendConversationMessageRequest
  ): AsyncGenerator<ConversationStreamEvent, void, unknown> {
    const stream = await openStream(`/${id}/messages`, data)
    yield* parseConversationStream(stream)
  },

  /** POST /conversations/{id}/regenerate — yields the SSE event union. */
  regenerate: async function* (
    id: string,
    data: RegenerateConversationRequest
  ): AsyncGenerator<ConversationStreamEvent, void, unknown> {
    const stream = await openStream(`/${id}/regenerate`, data)
    yield* parseConversationStream(stream)
  },

  /**
   * Attach an owned source to a conversation. The plan contract is a JSON
   * body; the current backend also accepts the id as a query parameter, so we
   * send both and remain compatible with either side.
   */
  attach: async (id: string, sourceId: string) => {
    const response = await apiClient.post<ConversationAttachment>(
      `/conversations/${id}/attachments`,
      { source_id: sourceId },
      { params: { source_id: sourceId } }
    )
    return response.data
  },

  uploadAttachment: async (id: string, file: File, notebookId?: string) => {
    const form = new FormData()
    form.append('file', file)
    const response = await apiClient.post<ConversationAttachment>(
      `/conversations/${id}/attachments/upload`,
      form,
      { params: notebookId ? { notebook_id: notebookId } : undefined }
    )
    return response.data
  },

  detach: async (id: string, attachmentId: string) => {
    await apiClient.delete(`/conversations/${id}/attachments/${attachmentId}`)
  },

  exportMarkdown: async (id: string) => {
    const response = await apiClient.get<string>(`/conversations/${id}/export`, {
      responseType: 'text',
      transformResponse: (data) => data,
    })
    return response.data
  },

  share: async (id: string, username: string) => {
    const response = await apiClient.post<ConversationShareResult>(
      `/conversations/${id}/share`,
      { username }
    )
    return response.data
  },

  revokeShare: async (id: string, username: string) => {
    await apiClient.delete(
      `/conversations/${id}/share/${encodeURIComponent(username)}`
    )
  },

  listMcpTools: async (sessionId?: string) => {
    const response = await apiClient.get<{ tools: McpToolDefinition[] }>(
      '/conversations/mcp/tools',
      { params: sessionId ? { session_id: sessionId } : undefined }
    )
    return response.data
  },

  explainSelection: async (id: string, data: ExplainSelectionRequest) => {
    const response = await apiClient.post<ExplainSelectionResponse>(
      `/conversations/${id}/selection`,
      data
    )
    return response.data
  },

  /**
   * Approve or reject a pending MCP call. The plan contract resumes the model
   * as SSE; the current backend answers JSON. Both shapes are normalized to
   * stream events so the hook has one code path.
   */
  decideToolCall: async function* (
    id: string,
    callId: string,
    approved: boolean
  ): AsyncGenerator<ConversationStreamEvent, void, unknown> {
    const token = getAuthToken()
    const response = await fetch(
      `${BASE_PATH}/${id}/tool-calls/${callId}/decision`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ approved }),
      }
    )
    if (!response.ok) {
      throw new Error(`HTTP error! status: ${response.status}`)
    }

    const contentType = response.headers.get('content-type') ?? ''
    if (contentType.includes('text/event-stream') && response.body) {
      yield* parseConversationStream(response.body)
      return
    }

    const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>
    yield {
      type: 'tool_result',
      call_id: callId,
      status: typeof payload.status === 'string' ? payload.status : undefined,
      result: typeof payload.result === 'string' ? payload.result : null,
      structured: payload.structured,
    }
    yield { type: 'complete' }
  },
}

export default conversationsApi
