import React from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { ConversationWorkspace } from './ConversationWorkspace'
import { useConversation } from '@/lib/hooks/use-conversation'
import {
  useConversations,
  useCreateConversation,
  useDeleteConversation,
  useMcpTools,
  useUpdateConversation,
} from '@/lib/hooks/use-conversations'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useSourceStatus } from '@/lib/hooks/use-sources'
import { conversationsApi } from '@/lib/api/conversations'
import { chatApi } from '@/lib/api/chat'
import type { Conversation } from '@/lib/types/api'

vi.mock('@/lib/hooks/use-conversation')
vi.mock('@/lib/hooks/use-conversations')
vi.mock('@/lib/hooks/use-notebooks')
vi.mock('@/lib/hooks/use-sources')
vi.mock('@tanstack/react-query', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>()
  return {
    ...actual,
    useQueryClient: () => ({ invalidateQueries: vi.fn() }),
  }
})
vi.mock('@/lib/hooks/use-models', () => ({
  useModelDefaults: () => ({ data: { default_chat_model: 'model:chat' } }),
  useModels: () => ({ data: [], isLoading: false }),
}))
vi.mock('@/lib/hooks/use-modal-manager', () => ({
  useModalManager: () => ({ openModal: vi.fn() }),
}))
vi.mock('@/components/sources/MessageActions', () => ({
  MessageActions: () => null,
}))
vi.mock('@/components/sources/ModelSelector', () => ({
  ModelSelector: () => <div>model-selector</div>,
}))
vi.mock('@/lib/api/conversations', () => ({
  conversationsApi: {
    detach: vi.fn().mockResolvedValue(undefined),
    exportMarkdown: vi.fn().mockResolvedValue('# exported'),
  },
}))
vi.mock('@/lib/api/chat', () => ({
  chatApi: { buildContext: vi.fn() },
}))

const conversation: Conversation = {
  id: 'chat_session:1',
  title: 'Existing conversation',
  mode: 'model',
  notebook_id: null,
  created: '2026-12-05T00:00:00Z',
  updated: '2026-12-05T00:00:00Z',
  message_count: 2,
  model_override: null,
  system_prompt: null,
  folder: null,
  pinned: false,
  mcp_enabled: false,
  mcp_tools: [],
  shared: false,
}

function conversationHook(overrides: Record<string, unknown> = {}) {
  return {
    conversation,
    isLoading: false,
    readOnly: false,
    messages: [],
    attachments: [],
    isStreaming: false,
    pendingToolCall: null,
    isDeciding: false,
    sendMessage: vi.fn().mockResolvedValue(true),
    regenerate: vi.fn().mockResolvedValue(true),
    approveToolCall: vi.fn(),
    rejectToolCall: vi.fn(),
    updateConversation: vi.fn(),
    addAttachment: vi.fn(),
    removeAttachment: vi.fn(),
    refetch: vi.fn(),
    ...overrides,
  } as unknown as ReturnType<typeof useConversation>
}

function mutation() {
  return {
    mutate: vi.fn(),
    mutateAsync: vi.fn().mockResolvedValue(conversation),
    isPending: false,
  }
}

describe('ConversationWorkspace', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.HTMLElement.prototype.scrollIntoView = vi.fn()
    Object.defineProperty(Range.prototype, 'getBoundingClientRect', {
      configurable: true,
      value: () => ({
        top: 200,
        bottom: 220,
        left: 100,
        right: 220,
        width: 120,
        height: 20,
        x: 100,
        y: 200,
        toJSON: () => ({}),
      }),
    })
    vi.mocked(useConversation).mockReturnValue(conversationHook())
    vi.mocked(useConversations).mockReturnValue({
      data: [conversation],
      isLoading: false,
    } as unknown as ReturnType<typeof useConversations>)
    vi.mocked(useCreateConversation).mockReturnValue(
      mutation() as unknown as ReturnType<typeof useCreateConversation>
    )
    vi.mocked(useUpdateConversation).mockReturnValue(
      mutation() as unknown as ReturnType<typeof useUpdateConversation>
    )
    vi.mocked(useDeleteConversation).mockReturnValue(
      mutation() as unknown as ReturnType<typeof useDeleteConversation>
    )
    vi.mocked(useMcpTools).mockReturnValue({
      data: { tools: [] },
      isLoading: false,
    } as unknown as ReturnType<typeof useMcpTools>)
    vi.mocked(useNotebooks).mockReturnValue({
      data: [{ id: 'notebook:1', name: 'Research' }],
      isLoading: false,
    } as unknown as ReturnType<typeof useNotebooks>)
    vi.mocked(useSourceStatus).mockReturnValue({
      data: { status: 'running' },
    } as unknown as ReturnType<typeof useSourceStatus>)
    vi.mocked(chatApi.buildContext).mockResolvedValue({
      context: { sources: [], notes: [] },
      token_count: 10,
      char_count: 20,
    })
  })

  afterEach(() => {
    Reflect.deleteProperty(Range.prototype, 'getBoundingClientRect')
    window.getSelection()?.removeAllRanges()
  })

  it('shows the model selector and system prompt editor in model mode', () => {
    render(<ConversationWorkspace mode="model" />)

    expect(screen.getByText('chat.model')).toBeInTheDocument()
    expect(screen.getByText('model-selector')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'navigation.settings' }))
    expect(screen.getByText('chat.systemPrompt')).toBeInTheDocument()
  })

  it('requires a notebook before the RAG composer is usable', () => {
    render(<ConversationWorkspace mode="rag" />)

    expect(screen.getByText('chat.notebookRequired')).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('lists attachments with processing state and can remove them', async () => {
    const removeAttachment = vi.fn()
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({
        attachments: [
          {
            id: 'chat_attachment:1',
            source_id: 'source:1',
            kind: 'file',
            mode: 'text',
            title: 'report.pdf',
            status: 'running',
          },
        ],
        removeAttachment,
      })
    )

    render(<ConversationWorkspace mode="model" />)

    expect(screen.getByText('report.pdf')).toBeInTheDocument()
    expect(screen.getByText('common.processing')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /common.remove/ }))
    await waitFor(() =>
      expect(conversationsApi.detach).toHaveBeenCalledWith(
        'chat_session:1',
        'chat_attachment:1'
      )
    )
    expect(removeAttachment).toHaveBeenCalledWith('chat_attachment:1')
  })

  it('renders a pending MCP tool call with approve/reject', () => {
    const approveToolCall = vi.fn()
    const rejectToolCall = vi.fn()
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({
        pendingToolCall: {
          id: 'chat_tool_call:1',
          tool: 'web_scraper',
          arguments: { url: 'https://example.com' },
          status: 'pending',
        },
        approveToolCall,
        rejectToolCall,
      })
    )

    render(<ConversationWorkspace mode="model" />)

    expect(screen.getByText('web_scraper')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /chat.approveTool/ }))
    expect(approveToolCall).toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: /chat.rejectTool/ }))
    expect(rejectToolCall).toHaveBeenCalled()
  })

  it('hides the composer and write actions for read-only shared conversations', () => {
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({ readOnly: true })
    )

    render(<ConversationWorkspace mode="model" />)

    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'navigation.settings' })).toBeNull()
    expect(screen.getAllByText('chat.sharedReadOnly').length).toBeGreaterThan(0)
  })

  it('sends the conversation context config in RAG mode', async () => {
    render(
      <ConversationWorkspace
        mode="rag"
        notebookId="notebook:1"
        contextConfig={{ sources: { 'source:1': 'full content' }, notes: {} }}
      />
    )

    await waitFor(() =>
      expect(chatApi.buildContext).toHaveBeenCalledWith({
        notebook_id: 'notebook:1',
        context_config: { sources: { 'source:1': 'full content' }, notes: {} },
      })
    )
  })

  it('shows the settings gear before any conversation exists in model mode', () => {
    vi.mocked(useConversations).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useConversations>)
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({ conversation: null })
    )

    render(<ConversationWorkspace mode="model" />)

    expect(
      screen.getByRole('button', { name: 'navigation.settings' })
    ).toBeInTheDocument()
  })

  it('applies pending MCP settings when the first message creates the conversation', async () => {
    vi.mocked(useConversations).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useConversations>)
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({ conversation: null })
    )
    vi.mocked(useMcpTools).mockReturnValue({
      data: {
        tools: [
          {
            name: 'web_scraper',
            description: 'Fetch a page',
            input_schema: { type: 'object' },
          },
        ],
      },
      isLoading: false,
    } as unknown as ReturnType<typeof useMcpTools>)
    const create = mutation()
    vi.mocked(useCreateConversation).mockReturnValue(
      create as unknown as ReturnType<typeof useCreateConversation>
    )

    render(<ConversationWorkspace mode="model" />)

    fireEvent.click(screen.getByRole('button', { name: 'navigation.settings' }))
    fireEvent.click(screen.getByLabelText('chat.mcpTools'))
    fireEvent.click(screen.getByText('web_scraper'))
    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'chat.send' }))

    await waitFor(() =>
      expect(create.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          mode: 'model',
          mcp_enabled: true,
          mcp_tools: ['web_scraper'],
        })
      )
    )
  })

  it('keeps the settings gear hidden before a conversation in RAG mode', () => {
    vi.mocked(useConversations).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useConversations>)
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({ conversation: null })
    )

    render(<ConversationWorkspace mode="rag" notebookId="notebook:1" />)

    expect(
      screen.queryByRole('button', { name: 'navigation.settings' })
    ).toBeNull()
  })

  it('starts a new conversation with the selected excerpt quoted', async () => {
    vi.mocked(useConversations).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useConversations>)
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({
        conversation: null,
        messages: [
          {
            id: 'chat_message:1',
            type: 'ai',
            content: 'Selectable answer',
            status: 'complete',
            citations: [],
            attachments: [],
          },
        ],
      })
    )
    const create = mutation()
    vi.mocked(useCreateConversation).mockReturnValue(
      create as unknown as ReturnType<typeof useCreateConversation>
    )

    render(<ConversationWorkspace mode="model" />)

    const answer = screen.getByText('Selectable answer')
    const range = document.createRange()
    range.selectNodeContents(answer)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
    fireEvent.mouseUp(answer)

    fireEvent.click(
      await screen.findByRole('button', { name: /chat.newChatFromSelection/ })
    )

    await waitFor(() =>
      expect(create.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          mode: 'model',
          title: 'Selectable answer',
        })
      )
    )
    expect(screen.getByRole('textbox')).toHaveValue('> Selectable answer\n\n')
  })
})
