import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { UserMenu } from './UserMenu'

const logoutMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/hooks/use-auth', () => ({
  useAuth: () => ({ logout: logoutMock }),
}))

vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: (selector: (state: unknown) => unknown) =>
    selector({
      user: { id: '1', username: 'alice', role: 'member', status: 'active' },
    }),
}))

function openMenu() {
  const trigger = screen.getByRole('button', { name: 'auth.account' })
  trigger.focus()
  fireEvent.keyDown(trigger, { key: 'Enter' })
}

describe('UserMenu', () => {
  beforeEach(() => {
    logoutMock.mockReset()
  })

  it('opens the change-password dialog', async () => {
    render(<UserMenu />)

    openMenu()
    fireEvent.click(await screen.findByText('auth.changePassword'))

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('auth.changePasswordDesc')).toBeInTheDocument()
  })

  it('opens the change-password dialog from the collapsed trigger', async () => {
    render(<UserMenu collapsed />)

    const trigger = screen.getByRole('button', { name: 'auth.account' })
    trigger.focus()
    fireEvent.keyDown(trigger, { key: 'Enter' })
    fireEvent.click(await screen.findByText('auth.changePassword'))

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('auth.changePasswordDesc')).toBeInTheDocument()
  })

  it('signs out from the menu', async () => {
    render(<UserMenu />)

    openMenu()
    fireEvent.click(await screen.findByText('common.signOut'))

    expect(logoutMock).toHaveBeenCalledTimes(1)
  })
})
