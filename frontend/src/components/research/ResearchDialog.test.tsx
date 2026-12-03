import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ResearchDialog } from './ResearchDialog'

const { researchMock } = vi.hoisted(() => ({
  researchMock: {
    candidates: [],
    jobStatus: 'completed',
    isPolling: false,
    isSubmittingSearch: false,
    isImporting: false,
    selectedIds: [],
    skippedCount: 7,
    startSearch: vi.fn(),
    importCandidates: vi.fn(),
    toggleCandidate: vi.fn(),
    toggleMany: vi.fn(),
    reset: vi.fn(),
  },
}))

vi.mock('@/lib/hooks/use-research', () => ({ useResearch: () => researchMock }))
vi.mock('@/lib/hooks/use-integrations', () => ({
  useMcpIntegration: () => ({ data: { ready: true } }),
}))
vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({
    t: (key: string, vars?: { count?: number }) =>
      vars?.count === undefined ? key : `${key}:${vars.count}`,
  }),
}))

describe('ResearchDialog', () => {
  it('reports hits already seen in the notebook', () => {
    render(<ResearchDialog open onOpenChange={vi.fn()} notebookId="notebook:1" />)

    expect(screen.getByText('research.skippedCount:7')).toBeInTheDocument()
  })
})
