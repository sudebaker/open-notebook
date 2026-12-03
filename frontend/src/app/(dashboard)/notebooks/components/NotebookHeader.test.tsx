import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NotebookResponse } from '@/lib/types/api'
import { NotebookHeader } from './NotebookHeader'

const mutateAsync = vi.fn()
const mutate = vi.fn()

vi.mock('@/lib/hooks/use-notebooks', () => ({
  useUpdateNotebook: () => ({ mutateAsync, mutate }),
}))

vi.mock('./NotebookDeleteDialog', () => ({
  NotebookDeleteDialog: ({ open }: { open: boolean }) =>
    open ? <div>delete-dialog</div> : null,
}))

const notebook: NotebookResponse = {
  id: 'notebook:n1',
  name: 'My notebook',
  description: 'old description',
  archived: false,
  created: '2026-01-01T00:00:00Z',
  updated: '2026-01-02T00:00:00Z',
  source_count: 0,
  note_count: 0,
}

describe('NotebookHeader', () => {
  beforeEach(() => {
    mutateAsync.mockReset()
    mutateAsync.mockResolvedValue(undefined)
    mutate.mockReset()
  })

  it('offers archive and delete from the actions menu', async () => {
    render(<NotebookHeader notebook={notebook} />)

    const actions = screen.getByRole('button', { name: 'common.actions' })
    actions.focus()
    fireEvent.keyDown(actions, { key: 'Enter' })
    expect(await screen.findByText('notebooks.archive')).toBeInTheDocument()
    expect(screen.getByText('common.delete')).toBeInTheDocument()

    fireEvent.click(screen.getByText('notebooks.archive'))
    expect(mutate).toHaveBeenCalledWith({
      id: 'notebook:n1',
      data: { archived: true },
    })

    const actionsAgain = screen.getByRole('button', { name: 'common.actions' })
    actionsAgain.focus()
    fireEvent.keyDown(actionsAgain, { key: 'Enter' })
    fireEvent.click(await screen.findByText('common.delete'))
    expect(await screen.findByText('delete-dialog')).toBeInTheDocument()
  })
})
