import React from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { CredentialItem } from './CredentialItem'
import { useDeleteModel, useTestModel, useUpdateModel } from '@/lib/hooks/use-models'
import { useCredential, useTestCredential } from '@/lib/hooks/use-credentials'
import type { Credential } from '@/lib/api/credentials'
import type { Model } from '@/lib/types/models'

vi.mock('@/lib/hooks/use-models')
vi.mock('@/lib/hooks/use-credentials')
vi.mock('./CredentialFormDialog', () => ({ CredentialFormDialog: () => null }))
vi.mock('./DeleteCredentialDialog', () => ({ DeleteCredentialDialog: () => null }))
vi.mock('./DiscoverModelsDialog', () => ({ DiscoverModelsDialog: () => null }))
vi.mock('./ModelTestResultDialog', () => ({ ModelTestResultDialog: () => null }))

const credential: Credential = {
  id: 'credential:1',
  name: 'OpenAI',
  provider: 'openai',
  modalities: ['language'],
  has_api_key: true,
  created: '2026-12-05T00:00:00Z',
  updated: '2026-12-05T00:00:00Z',
  model_count: 1,
}

function model(overrides: Partial<Model> = {}): Model {
  return {
    id: 'model:chat',
    name: 'gpt-4o',
    provider: 'openai',
    type: 'language',
    credential: 'credential:1',
    created: '2026-12-05T00:00:00Z',
    updated: '2026-12-05T00:00:00Z',
    ...overrides,
  }
}

describe('CredentialItem vision toggle', () => {
  const update = {
    mutate: vi.fn(),
    isPending: false,
  }

  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(useDeleteModel).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useDeleteModel>)
    vi.mocked(useTestModel).mockReturnValue({
      testModel: vi.fn(),
      isPending: false,
      testingModelId: null,
      testResult: null,
      testedModelName: '',
      clearResult: vi.fn(),
    } as unknown as ReturnType<typeof useTestModel>)
    vi.mocked(useUpdateModel).mockReturnValue(
      update as unknown as ReturnType<typeof useUpdateModel>
    )
    vi.mocked(useCredential).mockReturnValue({
      data: credential,
    } as unknown as ReturnType<typeof useCredential>)
    vi.mocked(useTestCredential).mockReturnValue({
      testCredential: vi.fn(),
      isPending: false,
      testResults: {},
    } as unknown as ReturnType<typeof useTestCredential>)
  })

  it('shows the vision state for a language model and toggles it off', () => {
    render(
      <CredentialItem
        credential={credential}
        models={[model({ supports_vision: true })]}
        defaults={null}
        allCredentials={[credential]}
      />
    )

    const toggle = screen.getByRole('button', { name: 'models.supportsVision' })
    expect(toggle).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(toggle)
    expect(update.mutate).toHaveBeenCalledWith({
      id: 'model:chat',
      supports_vision: false,
    })
  })

  it('does not show the vision toggle for non-language models', () => {
    render(
      <CredentialItem
        credential={credential}
        models={[model({ id: 'model:embed', type: 'embedding' })]}
        defaults={null}
        allCredentials={[credential]}
      />
    )

    expect(
      screen.queryByRole('button', { name: 'models.supportsVision' })
    ).not.toBeInTheDocument()
  })
})
