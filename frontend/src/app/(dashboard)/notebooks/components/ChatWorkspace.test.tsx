import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { ChatWorkspace } from './ChatWorkspace'

function renderWorkspace() {
  return render(
    <ChatWorkspace
      sourcesCount={9}
      notesCount={3}
      chat={(controls) => (
        <div>
          chat-area
          {controls}
        </div>
      )}
      sourcesPanel={<div>sources-panel</div>}
      notesPanel={<div>notes-panel</div>}
    />
  )
}

describe('ChatWorkspace', () => {
  it('starts chat-first and opens one panel at a time', () => {
    renderWorkspace()

    expect(screen.getByText('chat-area')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    const sourcesToggle = screen.getByRole('button', {
      name: /navigation.sources/,
    })
    fireEvent.click(sourcesToggle)

    expect(screen.getByRole('dialog')).toHaveTextContent('sources-panel')
    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'true')

    // The drawer is modal (focus trap + backdrop), so the toolbar is behind
    // the overlay; close it before opening the other panel.
    fireEvent.click(screen.getByRole('button', { name: 'common.close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'false')

    fireEvent.click(screen.getByRole('button', { name: /common.notes/ }))

    expect(screen.getByRole('dialog')).toHaveTextContent('notes-panel')
    expect(screen.queryByText('sources-panel')).not.toBeInTheDocument()
  })

  it('closes with the close button and with Escape', () => {
    renderWorkspace()

    fireEvent.click(screen.getByRole('button', { name: /navigation.sources/ }))
    fireEvent.click(screen.getByRole('button', { name: 'common.close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /common.notes/ }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape', code: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows the counts next to each toggle', () => {
    renderWorkspace()

    expect(
      screen.getByRole('button', { name: /navigation.sources/ })
    ).toHaveTextContent('9')
    expect(
      screen.getByRole('button', { name: /common.notes/ })
    ).toHaveTextContent('3')
  })
})
