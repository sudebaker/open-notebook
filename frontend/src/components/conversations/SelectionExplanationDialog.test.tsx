import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { SelectionExplanationDialog } from './SelectionExplanationDialog'
import { conversationsApi } from '@/lib/api/conversations'

vi.mock('@/lib/api/conversations', () => ({
  conversationsApi: {
    explainSelection: vi.fn(),
  },
}))

describe('SelectionExplanationDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows the loading state and then the explanation', async () => {
    let resolve: (value: { answer: string }) => void = () => {}
    vi.mocked(conversationsApi.explainSelection).mockReturnValue(
      new Promise((r) => {
        resolve = r
      })
    )

    render(
      <SelectionExplanationDialog
        open
        onOpenChange={vi.fn()}
        sessionId="chat_session:1"
        selection="the excerpt"
        message="the full answer"
      />
    )

    expect(screen.getByRole('status')).toHaveTextContent(
      'chat.explainingSelection'
    )

    resolve({ answer: 'It means X.' })

    expect(await screen.findByText('It means X.')).toBeInTheDocument()
    expect(conversationsApi.explainSelection).toHaveBeenCalledWith(
      'chat_session:1',
      { selection: 'the excerpt', message: 'the full answer' }
    )
  })

  it('retries after a failed explanation', async () => {
    vi.mocked(conversationsApi.explainSelection)
      .mockRejectedValueOnce(new Error('provider down'))
      .mockResolvedValueOnce({ answer: 'Recovered answer.' })

    render(
      <SelectionExplanationDialog
        open
        onOpenChange={vi.fn()}
        sessionId="chat_session:1"
        selection="the excerpt"
      />
    )

    expect(await screen.findByText('common.error')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'common.retry' }))

    expect(await screen.findByText('Recovered answer.')).toBeInTheDocument()
    await waitFor(() =>
      expect(conversationsApi.explainSelection).toHaveBeenCalledTimes(2)
    )
  })
})
