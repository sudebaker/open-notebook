import { render, screen } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ChatColumn } from './ChatColumn'
import { useNotes } from '@/lib/hooks/use-notes'
import { ConversationWorkspace } from '@/components/conversations/ConversationWorkspace'
import { useNotebookChat } from '@/lib/hooks/use-notebook-chat'

vi.mock('@/lib/hooks/use-notes')
vi.mock('@/lib/hooks/use-notebook-chat')
vi.mock('@/components/conversations/ConversationWorkspace', () => ({
  ConversationWorkspace: vi.fn(() => <div data-testid="conversation-workspace" />),
}))

function createNotesMock(overrides: { isLoading?: boolean } = {}) {
  return {
    data: [],
    isLoading: overrides.isLoading ?? false,
  } as unknown as ReturnType<typeof useNotes>
}

describe('ChatColumn', () => {
  const baseProps = {
    notebookId: 'test-notebook',
    contextSelections: {
      sources: {},
      notes: {},
    },
    sources: [],
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows loading spinner when fetching data', () => {
    vi.mocked(useNotes).mockReturnValue(createNotesMock({ isLoading: true }))

    render(<ChatColumn {...baseProps} sourcesLoading={true} />)

    expect(screen.getByTestId('loading-spinner')).toBeInTheDocument()
  })

  it('renders the shared RAG workspace with the notebook and context config', () => {
    vi.mocked(useNotes).mockReturnValue(
      createNotesMock({ isLoading: false })
    )

    render(
      <ChatColumn
        {...baseProps}
        sources={[
          {
            id: 'source:1',
            title: 'Source',
            embedded: true,
            embedded_chunks: 1,
            insights_count: 1,
            created: '2026-12-05T00:00:00Z',
            updated: '2026-12-05T00:00:00Z',
            asset: null,
          },
        ]}
        contextSelections={{
          sources: { 'source:1': 'insights' },
          notes: {},
        }}
        sourcesLoading={false}
      />
    )

    expect(screen.getByTestId('conversation-workspace')).toBeInTheDocument()
    const props = vi.mocked(ConversationWorkspace).mock.calls[0][0]
    expect(props).toMatchObject({
      mode: 'rag',
      notebookId: 'test-notebook',
      contextConfig: {
        sources: { 'source:1': 'insights' },
        notes: {},
      },
    })
  })

  it('no longer wires the legacy notebook chat hook', () => {
    vi.mocked(useNotes).mockReturnValue(createNotesMock({ isLoading: false }))

    render(<ChatColumn {...baseProps} sourcesLoading={false} />)

    expect(useNotebookChat).not.toHaveBeenCalled()
  })
})
