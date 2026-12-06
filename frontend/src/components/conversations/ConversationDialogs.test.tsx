import React from 'react'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ShareConversationDialog } from './ShareConversationDialog'
import { ConversationSettingsDialog } from './ConversationSettingsDialog'
import { ConversationWorkspace } from './ConversationWorkspace'
import { useConversation } from '@/lib/hooks/use-conversation'
import {
  useConversations,
  useCreateConversation,
  useDeleteConversation,
  useMcpTools,
  useRevokeShare,
  useShareConversation,
  useUpdateConversation,
} from '@/lib/hooks/use-conversations'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { conversationsApi } from '@/lib/api/conversations'
import { downloadConversationMarkdown } from '@/lib/utils/conversation-export'
import type { Conversation } from '@/lib/types/api'

vi.mock('@/lib/hooks/use-conversation')
vi.mock('@/lib/hooks/use-conversations')
vi.mock('@/lib/hooks/use-notebooks')
vi.mock('@/lib/hooks/use-notes', () => ({
  useCreateNote: () => ({ mutate: vi.fn(), isPending: false }),
}))
vi.mock('@tanstack/react-query', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>()
  return {
    ...actual,
    useQueryClient: () => ({ invalidateQueries: vi.fn() }),
  }
})
vi.mock('@/lib/hooks/use-sources', () => ({
  useSourceStatus: () => ({ data: { status: 'completed' } }),
}))
vi.mock('@/lib/hooks/use-models', () => ({
  useModelDefaults: () => ({ data: { default_chat_model: 'model:chat' } }),
  useModels: () => ({ data: [], isLoading: false }),
}))
vi.mock('@/lib/hooks/use-modal-manager', () => ({
  useModalManager: () => ({ openModal: vi.fn() }),
}))
vi.mock('@/components/sources/ModelSelector', () => ({
  ModelSelector: () => <div>model-selector</div>,
}))
vi.mock('@/lib/api/chat', () => ({
  chatApi: { buildContext: vi.fn().mockResolvedValue({ token_count: 1, char_count: 2, context: {} }) },
}))
vi.mock('@/lib/api/conversations', () => ({
  conversationsApi: {
    detach: vi.fn().mockResolvedValue(undefined),
    exportMarkdown: vi.fn().mockResolvedValue('# Test conversation'),
  },
}))

const conversation: Conversation = {
  id: 'chat_session:1',
  title: 'Test conversation',
  mode: 'model',
  notebook_id: null,
  created: '2026-12-05T00:00:00Z',
  updated: '2026-12-05T00:00:00Z',
  message_count: 2,
  model_override: null,
  system_prompt: 'Be terse',
  folder: 'Work',
  pinned: false,
  mcp_enabled: false,
  mcp_tools: [],
  shared: false,
}

function mutation(overrides: Record<string, unknown> = {}) {
  return {
    mutate: vi.fn(),
    mutateAsync: vi.fn().mockResolvedValue(conversation),
    isPending: false,
    ...overrides,
  }
}

function conversationHook(overrides: Record<string, unknown> = {}) {
  return {
    conversation,
    isLoading: false,
    readOnly: false,
    messages: [
      {
        id: 'chat_message:h1',
        type: 'human',
        content: 'original question',
        status: 'complete',
        citations: [],
        attachments: [],
      },
      {
        id: 'chat_message:a1',
        type: 'ai',
        content: 'original answer',
        status: 'complete',
        citations: [],
        attachments: [],
      },
    ],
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

describe('ShareConversationDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shares an exact username and revokes the recipient', async () => {
    const share = mutation({ mutateAsync: vi.fn().mockResolvedValue({ shared_with: 'user:b' }) })
    const revoke = mutation()
    vi.mocked(useShareConversation).mockReturnValue(
      share as unknown as ReturnType<typeof useShareConversation>
    )
    vi.mocked(useRevokeShare).mockReturnValue(
      revoke as unknown as ReturnType<typeof useRevokeShare>
    )

    render(
      <ShareConversationDialog
        conversationId="chat_session:1"
        open
        onOpenChange={vi.fn()}
      />
    )

    fireEvent.change(screen.getByLabelText('chat.shareUsername'), {
      target: { value: 'alice' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'chat.share' }))

    await waitFor(() => expect(share.mutateAsync).toHaveBeenCalledWith('alice'))
    expect(await screen.findByText('alice')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'common.remove: alice' }))
    await waitFor(() => expect(revoke.mutateAsync).toHaveBeenCalledWith('alice'))
    expect(screen.queryByText('alice')).not.toBeInTheDocument()
  })
})

describe('ConversationSettingsDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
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
  })

  it('selects and enables every MCP tool with one click', async () => {
    vi.mocked(useMcpTools).mockReturnValue({
      data: {
        tools: [
          {
            name: 'web_scraper',
            description: 'Fetch a page',
            input_schema: { type: 'object' },
          },
          {
            name: 'searxng_search',
            description: 'Search the web',
            input_schema: { type: 'object' },
          },
        ],
      },
      isLoading: false,
    } as unknown as ReturnType<typeof useMcpTools>)
    const update = mutation()
    vi.mocked(useUpdateConversation).mockReturnValue(
      update as unknown as ReturnType<typeof useUpdateConversation>
    )

    render(
      <ConversationSettingsDialog
        conversation={conversation}
        open
        onOpenChange={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'chat.selectAllTools' }))
    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    await waitFor(() =>
      expect(update.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          mcp_enabled: true,
          mcp_tools: ['web_scraper', 'searxng_search'],
        })
      )
    )
  })

  it('persists folder, pin, system prompt and MCP tools through update', async () => {
    const update = mutation()
    vi.mocked(useUpdateConversation).mockReturnValue(
      update as unknown as ReturnType<typeof useUpdateConversation>
    )

    render(
      <ConversationSettingsDialog
        conversation={conversation}
        open
        onOpenChange={vi.fn()}
      />
    )

    fireEvent.change(screen.getByLabelText('chat.folder'), {
      target: { value: 'Research' },
    })
    fireEvent.change(screen.getByLabelText('chat.systemPrompt'), {
      target: { value: 'Answer briefly' },
    })
    fireEvent.click(screen.getByText('chat.pin'))
    fireEvent.click(screen.getByLabelText('chat.mcpTools'))
    fireEvent.click(screen.getByText('web_scraper'))
    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    await waitFor(() =>
      expect(update.mutateAsync).toHaveBeenCalledWith({
        title: 'Test conversation',
        folder: 'Research',
        pinned: true,
        system_prompt: 'Answer briefly',
        mcp_enabled: true,
        mcp_tools: ['web_scraper'],
      })
    )
  })

  it('saves MCP choices as pending settings when no conversation exists yet', async () => {
    const onSavePendingSettings = vi.fn()
    const update = mutation()
    vi.mocked(useUpdateConversation).mockReturnValue(
      update as unknown as ReturnType<typeof useUpdateConversation>
    )

    render(
      <ConversationSettingsDialog
        conversation={null}
        mode="model"
        pendingSettings={null}
        onSavePendingSettings={onSavePendingSettings}
        open
        onOpenChange={vi.fn()}
      />
    )

    fireEvent.click(screen.getByLabelText('chat.mcpTools'))
    fireEvent.click(screen.getByText('web_scraper'))
    fireEvent.change(screen.getByLabelText('chat.systemPrompt'), {
      target: { value: 'Answer briefly' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    await waitFor(() =>
      expect(onSavePendingSettings).toHaveBeenCalledWith({
        system_prompt: 'Answer briefly',
        mcp_enabled: true,
        mcp_tools: ['web_scraper'],
      })
    )
    expect(update.mutateAsync).not.toHaveBeenCalled()
    expect(screen.queryByLabelText('common.title')).not.toBeInTheDocument()
  })

  it('does not offer MCP tools for a RAG conversation', () => {
    render(
      <ConversationSettingsDialog
        conversation={{ ...conversation, mode: 'rag' }}
        mode="rag"
        open
        onOpenChange={vi.fn()}
      />
    )

    expect(screen.queryByLabelText('chat.mcpTools')).not.toBeInTheDocument()
  })

  it('does not seed an existing conversation from pending settings', () => {
    render(
      <ConversationSettingsDialog
        conversation={{
          ...conversation,
          system_prompt: null,
          mcp_enabled: false,
          mcp_tools: [],
        }}
        mode="model"
        pendingSettings={{
          system_prompt: 'Pending prompt',
          mcp_enabled: true,
          mcp_tools: ['web_scraper'],
        }}
        open
        onOpenChange={vi.fn()}
      />
    )

    expect(screen.getByLabelText('chat.systemPrompt')).toHaveValue('')
    expect(screen.getByLabelText('chat.mcpTools')).not.toBeChecked()
  })
})

describe('Conversation export', () => {
  it('downloads a Markdown blob named after the conversation', async () => {
    const createObjectURL = vi.fn().mockReturnValue('blob:test')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL })
    const created: HTMLElement[] = []
    const realCreateElement = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation((tagName: string) => {
      const element = realCreateElement(tagName)
      created.push(element)
      return element
    })
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})

    await downloadConversationMarkdown('chat_session:1', 'Test conversation')

    expect(conversationsApi.exportMarkdown).toHaveBeenCalledWith('chat_session:1')
    expect(createObjectURL).toHaveBeenCalled()
    expect(click).toHaveBeenCalled()
    const anchor = created.find((element) => element.tagName === 'A') as
      | HTMLAnchorElement
      | undefined
    expect(anchor?.download).toBe('Test-conversation.md')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:test')

    click.mockRestore()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
})

describe('ConversationWorkspace edit and regenerate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.HTMLElement.prototype.scrollIntoView = vi.fn()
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
    vi.mocked(useNotebooks).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useNotebooks>)
    vi.mocked(useMcpTools).mockReturnValue({
      data: { tools: [] },
      isLoading: false,
    } as unknown as ReturnType<typeof useMcpTools>)
  })

  it('edits the latest human message through regenerate(messageId, content)', async () => {
    const regenerate = vi.fn().mockResolvedValue(true)
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({ regenerate })
    )

    render(<ConversationWorkspace mode="model" />)

    fireEvent.click(screen.getByRole('button', { name: 'chat.editMessage' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByRole('textbox'), {
      target: { value: 'edited question' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'chat.regenerate' }))

    await waitFor(() =>
      expect(regenerate).toHaveBeenCalledWith(
        'chat_message:h1',
        'edited question'
      )
    )
  })

  it('regenerates an assistant answer from its preceding human turn', () => {
    const regenerate = vi.fn().mockResolvedValue(true)
    vi.mocked(useConversation).mockReturnValue(
      conversationHook({ regenerate })
    )

    render(<ConversationWorkspace mode="model" />)

    fireEvent.click(screen.getByRole('button', { name: 'chat.regenerate' }))
    expect(regenerate).toHaveBeenCalledWith('chat_message:h1')
  })
})
