import React from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { useSearchParams } from 'next/navigation'
import SearchPage from './page'
import { ConversationWorkspace } from '@/components/conversations/ConversationWorkspace'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useNotebookSources } from '@/lib/hooks/use-sources'
import { useNotes } from '@/lib/hooks/use-notes'
import { useAsk } from '@/lib/hooks/use-ask'
import { useSearch } from '@/lib/hooks/use-search'
import { useModalManager } from '@/lib/hooks/use-modal-manager'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => '/search',
  useSearchParams: vi.fn(),
}))

vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

vi.mock('@/components/conversations/ConversationWorkspace', () => ({
  ConversationWorkspace: vi.fn((props: {
    mode: string
    notebookId?: string
    contextConfig?: unknown
  }) => (
    <div data-testid="rag-workspace">
      {props.mode}:{props.notebookId ?? 'none'}
    </div>
  )),
}))

vi.mock('@/components/search/NotebookScopeSelector', () => ({
  NotebookScopeSelector: () => <div data-testid="notebook-scope" />,
}))

vi.mock('@/lib/hooks/use-search', () => ({
  useSearch: vi.fn(),
}))
vi.mock('@/lib/hooks/use-models', () => ({
  useModelDefaults: () => ({
    data: { default_embedding_model: 'model:embed' },
    isLoading: false,
  }),
}))
vi.mock('@/lib/hooks/use-modal-manager', () => ({
  useModalManager: vi.fn(),
}))
vi.mock('@/lib/hooks/use-notebooks')
vi.mock('@/lib/hooks/use-sources')
vi.mock('@/lib/hooks/use-notes')
vi.mock('@/lib/hooks/use-ask', () => ({ useAsk: vi.fn() }))

const mockUseSearchParams = vi.mocked(useSearchParams)
const mockUseSearch = vi.mocked(useSearch)
const mockUseModalManager = vi.mocked(useModalManager)

function searchMutation(data?: unknown) {
  return {
    mutate: vi.fn(),
    isPending: false,
    data,
  }
}

function searchResult() {
  return {
    data: {
      results: [
        {
          id: 'source_insight:matched-insight',
          parent_id: 'source:parent-source',
          title: 'Matched insight',
          final_score: 0.9,
          created: '2026-01-01T00:00:00Z',
          updated: '2026-01-01T00:00:00Z',
        },
      ],
      total_count: 1,
      search_type: 'text',
    },
    isPending: false,
    mutate: vi.fn(),
  }
}

describe('SearchPage', () => {
  const openModal = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    mockUseSearchParams.mockReturnValue(
      new URLSearchParams('') as ReturnType<typeof useSearchParams>
    )
    mockUseSearch.mockReturnValue(
      searchMutation() as unknown as ReturnType<typeof useSearch>
    )
    mockUseModalManager.mockReturnValue({
      openModal,
    } as unknown as ReturnType<typeof useModalManager>)
    vi.mocked(useNotebooks).mockReturnValue({
      data: [{ id: 'notebook:1', name: 'Research' }],
    } as unknown as ReturnType<typeof useNotebooks>)
    vi.mocked(useNotebookSources).mockReturnValue({
      sources: [
        {
          id: 'source:1',
          title: 'Paper',
          insights_count: 0,
          embedded: true,
          embedded_chunks: 1,
          created: '2026-12-05T00:00:00Z',
          updated: '2026-12-05T00:00:00Z',
          asset: null,
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useNotebookSources>)
    vi.mocked(useNotes).mockReturnValue({
      data: [
        {
          id: 'note:1',
          title: 'Note',
          content: 'text',
          note_type: 'human',
          created: '2026-12-05T00:00:00Z',
          updated: '2026-12-05T00:00:00Z',
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useNotes>)
    vi.mocked(useAsk).mockReturnValue({} as ReturnType<typeof useAsk>)
  })

  it('opens the record that matched instead of its parent source', () => {
    mockUseSearchParams.mockReturnValue(
      new URLSearchParams('mode=search') as ReturnType<typeof useSearchParams>
    )
    mockUseSearch.mockReturnValue(
      searchResult() as unknown as ReturnType<typeof useSearch>
    )

    render(<SearchPage />)

    fireEvent.click(screen.getByRole('button', { name: 'Matched insight' }))

    expect(openModal).toHaveBeenCalledWith('insight', 'matched-insight')
  })

  it('auto-runs a search from URL parameters', async () => {
    mockUseSearchParams.mockReturnValue(
      new URLSearchParams('mode=search&q=budget') as ReturnType<typeof useSearchParams>
    )
    const mutate = vi.fn()
    mockUseSearch.mockReturnValue({
      mutate,
      isPending: false,
      data: undefined,
    } as unknown as ReturnType<typeof useSearch>)

    render(<SearchPage />)

    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith(
        expect.objectContaining({ query: 'budget', type: 'text', limit: 100 })
      )
    )
  })

  it('has RAG and Search tabs and no longer calls the old Ask hook', () => {
    render(<SearchPage />)

    expect(screen.getByRole('tab', { name: /chat.modeRag/ })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /searchPage.search/ })).toBeInTheDocument()
    expect(useAsk).not.toHaveBeenCalled()
  })

  it('requires a notebook before rendering the RAG workspace', () => {
    render(<SearchPage />)

    expect(screen.queryByTestId('rag-workspace')).not.toBeInTheDocument()
    expect(screen.getByText('chat.notebookRequired')).toBeInTheDocument()
  })

  it('passes the notebook and context config to the shared workspace', async () => {
    render(<SearchPage />)

    fireEvent.change(screen.getByLabelText('common.notebook'), {
      target: { value: 'notebook:1' },
    })

    expect(await screen.findByTestId('rag-workspace')).toHaveTextContent(
      'rag:notebook:1'
    )

    await waitFor(() => {
      const props = vi.mocked(ConversationWorkspace).mock.calls.at(-1)?.[0]
      expect(props?.contextConfig).toEqual({
        sources: { 'source:1': 'full content' },
        notes: { 'note:1': 'full content' },
      })
    })
  })
})
