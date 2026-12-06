import React from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import ChatPage from './page'
import { ConversationList } from '@/components/conversations/ConversationList'
import { ConversationWorkspace } from '@/components/conversations/ConversationWorkspace'
import {
  useConversations,
  useCreateConversation,
  useSharedConversations,
} from '@/lib/hooks/use-conversations'
import { conversationsApi } from '@/lib/api/conversations'
import type { Conversation } from '@/lib/types/api'

vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

vi.mock('@/components/conversations/ConversationList', () => ({
  ConversationList: vi.fn((props: {
    conversations: Conversation[]
    sharedConversations: Conversation[]
    currentId: string | null
    onSelect: (id: string) => void
    onCreate: () => void
    onTogglePin: (conversation: Conversation) => void
    onSearchChange: (query: string) => void
  }) => (
    <div>
      <button onClick={props.onCreate}>create-conversation</button>
      <input
        aria-label="search-conversations"
        onChange={(event) => props.onSearchChange(event.target.value)}
      />
      {props.conversations.map((conversation) => (
        <button key={conversation.id} onClick={() => props.onSelect(conversation.id)}>
          select-{conversation.title}
        </button>
      ))}
      {props.sharedConversations.map((conversation) => (
        <button key={conversation.id} onClick={() => props.onSelect(conversation.id)}>
          shared-{conversation.title}
        </button>
      ))}
      {props.conversations[0] && (
        <button onClick={() => props.onTogglePin(props.conversations[0])}>
          pin-conversation
        </button>
      )}
      <span data-testid="active-id">{props.currentId ?? 'none'}</span>
    </div>
  )),
}))

vi.mock('@/components/conversations/ConversationWorkspace', () => ({
  ConversationWorkspace: vi.fn((props: {
    mode: string
    conversationId: string | null
    pendingSettings?: { mcp_tools: string[] } | null
    onPendingSettingsChange?: (
      settings: {
        system_prompt: string | null
        mcp_enabled: boolean
        mcp_tools: string[]
      } | null
    ) => void
  }) => (
    <div data-testid="workspace">
      {props.mode}:{props.conversationId ?? 'none'}
      <button
        onClick={() =>
          props.onPendingSettingsChange?.({
            system_prompt: null,
            mcp_enabled: true,
            mcp_tools: ['web_scraper'],
          })
        }
      >
        set-pending
      </button>
      <span data-testid="pending">
        {props.pendingSettings?.mcp_tools.join(',') ?? 'none'}
      </span>
    </div>
  )),
}))

vi.mock('@tanstack/react-query', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>()
  return {
    ...actual,
    useQueryClient: () => ({ invalidateQueries: vi.fn() }),
  }
})

vi.mock('@/lib/hooks/use-conversations')
vi.mock('@/lib/api/conversations', () => ({
  conversationsApi: {
    update: vi.fn().mockResolvedValue({}),
    remove: vi.fn().mockResolvedValue(undefined),
    exportMarkdown: vi.fn().mockResolvedValue('# md'),
  },
}))

const conversation: Conversation = {
  id: 'chat_session:1',
  title: 'First chat',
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

const sharedConversation: Conversation = {
  ...conversation,
  id: 'chat_session:shared',
  title: 'Shared chat',
  shared: true,
}

describe('ChatPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(useConversations).mockReturnValue({
      data: [conversation],
      isLoading: false,
    } as unknown as ReturnType<typeof useConversations>)
    vi.mocked(useSharedConversations).mockReturnValue({
      data: [sharedConversation],
      isLoading: false,
    } as unknown as ReturnType<typeof useSharedConversations>)
    vi.mocked(useCreateConversation).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(conversation),
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useCreateConversation>)
  })

  it('renders the shared workspace in model mode', () => {
    render(<ChatPage />)

    expect(screen.getByTestId('workspace')).toHaveTextContent('model:none')
  })

  it('creates a chat and selects it', async () => {
    const mutateAsync = vi.fn().mockResolvedValue(conversation)
    vi.mocked(useCreateConversation).mockReturnValue({
      mutateAsync,
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useCreateConversation>)

    render(<ChatPage />)
    fireEvent.click(screen.getByText('create-conversation'))

    expect(mutateAsync).toHaveBeenCalledWith({
      mode: 'model',
      title: 'chat.newConversation',
    })
    expect(await screen.findByTestId('active-id')).toHaveTextContent(
      'chat_session:1'
    )
    expect(screen.getByTestId('workspace')).toHaveTextContent(
      'model:chat_session:1'
    )
  })

  it('applies pending settings when the sidebar creates the first conversation', async () => {
    const mutateAsync = vi.fn().mockResolvedValue(conversation)
    vi.mocked(useCreateConversation).mockReturnValue({
      mutateAsync,
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useCreateConversation>)

    render(<ChatPage />)
    fireEvent.click(screen.getByText('set-pending'))
    fireEvent.click(screen.getByText('create-conversation'))

    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        mode: 'model',
        mcp_enabled: true,
        mcp_tools: ['web_scraper'],
      })
    )
    await waitFor(() =>
      expect(screen.getByTestId('pending')).toHaveTextContent('none')
    )
  })

  it('passes the selected conversation to the workspace', () => {
    render(<ChatPage />)
    fireEvent.click(screen.getByText('select-First chat'))

    expect(screen.getByTestId('workspace')).toHaveTextContent(
      'model:chat_session:1'
    )
  })

  it('lists shared conversations and opens them read-only', () => {
    render(<ChatPage />)
    fireEvent.click(screen.getByText('shared-Shared chat'))

    expect(screen.getByTestId('workspace')).toHaveTextContent(
      'model:chat_session:shared'
    )
    const props = vi.mocked(ConversationWorkspace).mock.calls.at(-1)?.[0]
    expect(props?.mode).toBe('model')
  })

  it('drives server-side conversation search from the list input', () => {
    render(<ChatPage />)
    fireEvent.change(screen.getByLabelText('search-conversations'), {
      target: { value: 'budget' },
    })

    expect(useConversations).toHaveBeenLastCalledWith(
      expect.objectContaining({ mode: 'model', q: 'budget' })
    )
  })

  it('toggles pin through the conversations API', async () => {
    render(<ChatPage />)
    fireEvent.click(screen.getByText('pin-conversation'))

    expect(conversationsApi.update).toHaveBeenCalledWith('chat_session:1', {
      pinned: true,
    })
  })

  it('keeps the list and workspace wired through the page', () => {
    render(<ChatPage />)
    const props = vi.mocked(ConversationList).mock.calls.at(-1)?.[0]
    expect(props?.sharedConversations).toHaveLength(1)
  })
})
