import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { UsersManager } from './UsersManager'
import {
  createUser,
  deleteUser,
  listUsers,
  revokeUserSessions,
} from '@/lib/api/users'

vi.mock('@/lib/api/users', () => ({
  listUsers: vi.fn().mockResolvedValue([
    { id: 'user:1', username: 'alice', role: 'admin', status: 'active', created: null },
    { id: 'user:2', username: 'bob', role: 'member', status: 'disabled', created: null },
  ]),
  createUser: vi.fn(),
  updateUser: vi.fn(),
  deleteUser: vi.fn(),
  resetUserPassword: vi.fn(),
  revokeUserSessions: vi.fn(),
}))

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))

vi.mock('@/lib/hooks/use-toast', () => ({
  useToast: () => ({ toast: vi.fn() }),
}))

const USERS = [
  { id: 'user:1', username: 'alice', role: 'admin' as const, status: 'active' as const, created: null },
  { id: 'user:2', username: 'bob', role: 'member' as const, status: 'disabled' as const, created: null },
]

function renderManager() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <UsersManager />
    </QueryClientProvider>,
  )
}

describe('UsersManager', () => {
  beforeEach(() => {
    vi.mocked(listUsers).mockResolvedValue(USERS)
  })

  it('lists the existing users', async () => {
    renderManager()
    expect(await screen.findByText('alice')).toBeInTheDocument()
    expect(await screen.findByText('bob')).toBeInTheDocument()
    expect(screen.getByText('users.active')).toBeInTheDocument()
    expect(screen.getByText('users.disabled')).toBeInTheDocument()
  })

  it('creates a user from the dialog', async () => {
    renderManager()
    await screen.findByText('alice')

    fireEvent.click(screen.getByRole('button', { name: 'users.addUser' }))
    fireEvent.change(screen.getByLabelText('users.username'), {
      target: { value: 'carol' },
    })
    fireEvent.change(screen.getByLabelText('auth.password'), {
      target: { value: 'password123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'common.add' }))

    await waitFor(() =>
      expect(createUser).toHaveBeenCalledWith({
        username: 'carol',
        password: 'password123',
        role: 'member',
      }),
    )
  })

  it('explains a duplicate username instead of a last-admin conflict', async () => {
    vi.mocked(createUser).mockRejectedValueOnce({
      response: {
        status: 409,
        data: { detail: 'Username already exists' },
      },
    })
    renderManager()
    await screen.findByText('alice')

    fireEvent.click(screen.getByRole('button', { name: 'users.addUser' }))
    fireEvent.change(screen.getByLabelText('users.username'), {
      target: { value: 'alice' },
    })
    fireEvent.change(screen.getByLabelText('auth.password'), {
      target: { value: 'password123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'common.add' }))

    expect(await screen.findByText('users.usernameTaken')).toBeInTheDocument()
  })

  it('revokes the sessions of a user', async () => {
    renderManager()
    await screen.findByText('alice')

    fireEvent.click(screen.getAllByText('users.revokeSessions')[0])

    await waitFor(() =>
      expect(revokeUserSessions).toHaveBeenCalledWith('user:1'),
    )
  })

  it('shows a readable message when the last administrator cannot be deleted', async () => {
    vi.mocked(deleteUser).mockRejectedValueOnce({
      response: {
        status: 409,
        data: { detail: 'Cannot remove the last active administrator' },
      },
    })
    renderManager()
    await screen.findByText('alice')

    fireEvent.click(screen.getAllByText('users.deleteUser')[0])
    fireEvent.click(await screen.findByRole('button', { name: 'common.delete' }))

    expect(await screen.findByText('users.lastAdminError')).toBeInTheDocument()
  })

  it('explains that an administrator cannot delete their own account', async () => {
    vi.mocked(deleteUser).mockRejectedValueOnce({
      response: {
        status: 400,
        data: { detail: 'An administrator cannot delete their own account' },
      },
    })
    renderManager()
    await screen.findByText('alice')

    fireEvent.click(screen.getAllByText('users.deleteUser')[0])
    fireEvent.click(await screen.findByRole('button', { name: 'common.delete' }))

    expect(await screen.findByText('users.selfDeleteError')).toBeInTheDocument()
  })
})
