import React from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { DefaultModelSelectors } from './DefaultModelSelectors'
import { useAutoAssignDefaults, useUpdateModelDefaults } from '@/lib/hooks/use-models'
import type { Model, ModelDefaults } from '@/lib/types/models'

vi.mock('@/lib/hooks/use-models')
vi.mock('./EmbeddingModelChangeDialog', () => ({
  EmbeddingModelChangeDialog: () => null,
}))

const models: Model[] = [
  {
    id: 'model:chat',
    name: 'Chat Model',
    provider: 'openai',
    type: 'language',
    created: '2026-12-05T00:00:00Z',
    updated: '2026-12-05T00:00:00Z',
  },
  {
    id: 'model:vision',
    name: 'Vision Model',
    provider: 'openai',
    type: 'language',
    supports_vision: true,
    created: '2026-12-05T00:00:00Z',
    updated: '2026-12-05T00:00:00Z',
  },
  {
    id: 'model:embed',
    name: 'Embedding Model',
    provider: 'openai',
    type: 'embedding',
    created: '2026-12-05T00:00:00Z',
    updated: '2026-12-05T00:00:00Z',
  },
]

const defaults: ModelDefaults = {
  default_chat_model: 'model:chat',
  default_embedding_model: 'model:embed',
  default_vision_model: null,
}

describe('DefaultModelSelectors vision default', () => {
  const updateDefaults = {
    mutate: vi.fn(),
    isPending: false,
  }

  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(useUpdateModelDefaults).mockReturnValue(
      updateDefaults as unknown as ReturnType<typeof useUpdateModelDefaults>
    )
    vi.mocked(useAutoAssignDefaults).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useAutoAssignDefaults>)
    Element.prototype.hasPointerCapture = vi.fn()
    Element.prototype.releasePointerCapture = vi.fn()
    Element.prototype.scrollIntoView = vi.fn()
  })

  it('shows a vision selector in the advanced defaults and saves it', async () => {
    render(<DefaultModelSelectors models={models} defaults={defaults} />)

    expect(screen.getByText('models.visionModelLabel')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('models.visionModelLabel'))
    fireEvent.click(await screen.findByText('Vision Model'))

    await waitFor(() =>
      expect(updateDefaults.mutate).toHaveBeenCalledWith({
        default_vision_model: 'model:vision',
      })
    )
  })
})
