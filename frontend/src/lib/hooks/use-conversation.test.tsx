import React from 'react'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useConversation } from './use-conversation'
import { useCreateConversation, useDeleteConversation, useUpdateConversation } from './use-conversations'
import { conversationsApi } from '@/lib/api/conversations'
import type { Conversation, ConversationStreamEvent } from '@/lib/types/api'

vi.mock('@/lib/api/conversations', () => ({
  conversationsApi: {
    get: vi.fn(),
    messages: vi.fn(),
    sendMessage: vi.fn(),
    regenerate: vi.fn(),
    decideToolCall: vi.fn(),
    update: vi.fn(),
    create: vi.fn(),
    remove: vi.fn(),
    share: vi.fn(),
    revokeShare: vi.fn(),
    exportMarkdown: vi.fn(),
    listMcpTools: vi.fn(),
  },
}))

const conversation: Conversation = {
  id: 'chat_session:1',
  title: 'Test',
  mode: 'model',
  notebook_id: null,
  created: '2026-12-05T00:00:00Z',
  updated: '2026-12-05T00:00:00Z',
  message_count: 0,
  model_override: null,
  system_prompt: null,
  folder: null,
  pinned: false,
  mcp_enabled: false,
  mcp_tools: [],
  shared: false,
}

async function* events(items: ConversationStreamEvent[]) {
  for (const item of items) yield item
}

function wrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
}

function makeClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
}

describe('useConversation', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(conversationsApi.get).mockResolvedValue(conversation)
    vi.mocked(conversationsApi.messages).mockResolvedValue([])
    vi.mocked(conversationsApi.update).mockResolvedValue(conversation)
    vi.mocked(conversationsApi.create).mockResolvedValue(conversation)
    vi.mocked(conversationsApi.remove).mockResolvedValue(undefined)
  })

  it('appends streamed tokens to the AI message and persists its id', async () => {
    vi.mocked(conversationsApi.sendMessage).mockImplementation(() =>
      events([
        { type: 'user_message', id: 'chat_message:10', content: 'hello' },
        { type: 'token', content: 'Hel' },
        { type: 'token', content: 'lo' },
        { type: 'message_complete', id: 'chat_message:11', model: 'model:chat' },
        { type: 'complete' },
      ])
    )

    const queryClient = makeClient()
    const { result } = renderHook(() => useConversation('chat_session:1'), {
      wrapper: wrapper(queryClient),
    })

    await waitFor(() => expect(result.current.isLoading).toBe(false))
    await act(async () => {
      await result.current.sendMessage('hello')
    })

    expect(result.current.messages).toHaveLength(2)
    expect(result.current.messages[0]).toMatchObject({
      id: 'chat_message:10',
      type: 'human',
      content: 'hello',
    })
    expect(result.current.messages[1]).toMatchObject({
      id: 'chat_message:11',
      type: 'ai',
      content: 'Hello',
      model: 'model:chat',
      status: 'complete',
    })
  })

  it('keeps streamed follow-up suggestions until the next send', async () => {
    vi.mocked(conversationsApi.sendMessage).mockImplementation(() =>
      events([
        { type: 'user_message', id: 'chat_message:10', content: 'hello' },
        { type: 'token', content: 'Hi' },
        { type: 'message_complete', id: 'chat_message:11' },
        {
          type: 'suggestions',
          suggestions: ['What is X?', 'Why does it matter?', 'How is it measured?'],
        },
        { type: 'complete' },
      ])
    )

    const { result } = renderHook(() => useConversation('chat_session:1'), {
      wrapper: wrapper(makeClient()),
    })

    await waitFor(() => expect(result.current.isLoading).toBe(false))
    await act(async () => {
      await result.current.sendMessage('hello')
    })

    expect(result.current.suggestions).toEqual([
      'What is X?',
      'Why does it matter?',
      'How is it measured?',
    ])

    vi.mocked(conversationsApi.sendMessage).mockImplementation(() =>
      events([
        { type: 'user_message', id: 'chat_message:12', content: 'again' },
        { type: 'token', content: 'ok' },
        { type: 'message_complete', id: 'chat_message:13' },
        { type: 'complete' },
      ])
    )
    await act(async () => {
      await result.current.sendMessage('again')
    })

    expect(result.current.suggestions).toEqual([])
  })

  it('clears suggestions when switching to another session', async () => {
    vi.mocked(conversationsApi.sendMessage).mockImplementation(() =>
      events([
        { type: 'user_message', id: 'chat_message:10', content: 'hello' },
        { type: 'token', content: 'Hi' },
        { type: 'message_complete', id: 'chat_message:11' },
        { type: 'suggestions', suggestions: ['What is X?'] },
        { type: 'complete' },
      ])
    )

    const { result, rerender } = renderHook(
      ({ id }: { id: string }) => useConversation(id),
      {
        wrapper: wrapper(makeClient()),
        initialProps: { id: 'chat_session:1' },
      }
    )

    await waitFor(() => expect(result.current.isLoading).toBe(false))
    await act(async () => {
      await result.current.sendMessage('hello')
    })
    expect(result.current.suggestions).toEqual(['What is X?'])

    rerender({ id: 'chat_session:2' })

    await waitFor(() => expect(result.current.suggestions).toEqual([]))
  })

  it('stops on tool_approval_required and resumes after approval', async () => {
    const pendingCall = {
      id: 'chat_tool_call:1',
      tool: 'web_scraper',
      arguments: { url: 'https://example.com' },
      status: 'pending' as const,
    }
    vi.mocked(conversationsApi.sendMessage).mockImplementation(() =>
      events([
        { type: 'user_message', id: 'chat_message:10', content: 'fetch it' },
        { type: 'token', content: 'Checking' },
        {
          type: 'tool_approval_required',
          tool_call: pendingCall,
        },
        { type: 'token', content: ' never read' },
      ])
    )
    vi.mocked(conversationsApi.decideToolCall).mockImplementation(() =>
      events([
        { type: 'tool_result', call_id: pendingCall.id, status: 'completed' },
        { type: 'token', content: ' done' },
        { type: 'message_complete', id: 'chat_message:12' },
        { type: 'complete' },
      ])
    )

    const { result } = renderHook(() => useConversation('chat_session:1'), {
      wrapper: wrapper(makeClient()),
    })
    await waitFor(() => expect(result.current.isLoading).toBe(false))

    await act(async () => {
      await result.current.sendMessage('fetch it')
    })

    expect(result.current.pendingToolCall).toEqual(pendingCall)
    expect(result.current.messages[1].content).toBe('Checking')

    await act(async () => {
      await result.current.approveToolCall()
    })

    expect(conversationsApi.decideToolCall).toHaveBeenCalledWith(
      'chat_session:1',
      pendingCall.id,
      true
    )
    expect(result.current.pendingToolCall).toBeNull()
    expect(result.current.messages[1].content).toBe('Checking done')
    expect(result.current.messages[1].id).toBe('chat_message:12')
  })

  it('removes the optimistic turn and reports failure when the stream errors', async () => {
    vi.mocked(conversationsApi.sendMessage).mockImplementation(() =>
      events([{ type: 'error', message: 'model exploded' }])
    )

    const { result } = renderHook(() => useConversation('chat_session:1'), {
      wrapper: wrapper(makeClient()),
    })
    await waitFor(() => expect(result.current.isLoading).toBe(false))

    let sent = true
    await act(async () => {
      sent = await result.current.sendMessage('hello')
    })

    expect(sent).toBe(false)
    expect(result.current.messages).toEqual([])
  })

  it('regenerates from the supplied human message and truncates later turns', async () => {
    vi.mocked(conversationsApi.messages).mockResolvedValue([
      {
        id: 'chat_message:1',
        type: 'human',
        content: 'first',
        status: 'complete',
        citations: [],
        attachments: [],
      },
      {
        id: 'chat_message:2',
        type: 'ai',
        content: 'answer',
        status: 'complete',
        citations: [],
        attachments: [],
      },
    ])
    vi.mocked(conversationsApi.regenerate).mockImplementation(() =>
      events([
        { type: 'token', content: 'new answer' },
        { type: 'message_complete', id: 'chat_message:3' },
        { type: 'complete' },
      ])
    )

    const { result } = renderHook(() => useConversation('chat_session:1'), {
      wrapper: wrapper(makeClient()),
    })
    await waitFor(() => expect(result.current.messages).toHaveLength(2))

    await act(async () => {
      await result.current.regenerate('chat_message:1')
    })

    expect(conversationsApi.regenerate).toHaveBeenCalledWith('chat_session:1', {
      message_id: 'chat_message:1',
      content: undefined,
    })
    expect(result.current.messages.map((message) => message.content)).toEqual([
      'first',
      'new answer',
    ])
  })
})

describe('conversation mutations', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('invalidates the conversation query keys after create/update/delete', async () => {
    vi.mocked(conversationsApi.create).mockResolvedValue(conversation)
    vi.mocked(conversationsApi.update).mockResolvedValue(conversation)
    vi.mocked(conversationsApi.remove).mockResolvedValue(undefined)
    const queryClient = makeClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')

    const { result } = renderHook(
      () => ({
        create: useCreateConversation(),
        update: useUpdateConversation(conversation.id),
        remove: useDeleteConversation(),
      }),
      { wrapper: wrapper(queryClient) }
    )

    await act(async () => {
      await result.current.create.mutateAsync({
        mode: 'model',
        title: 'Test',
      })
      await result.current.update.mutateAsync({ pinned: true })
      await result.current.remove.mutateAsync(conversation.id)
    })

    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['conversations'] })
  })
})
