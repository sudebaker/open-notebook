import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AdminOnly } from './AdminOnly'

const mockAuth = vi.hoisted(() => ({
  state: {
    user: {
      id: 'user:1',
      username: 'alice',
      role: 'member' as 'admin' | 'member',
      status: 'active',
    },
  },
}))

vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: (selector: (state: typeof mockAuth.state) => unknown) =>
    selector(mockAuth.state),
}))

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))

describe('AdminOnly', () => {
  beforeEach(() => {
    mockAuth.state.user.role = 'member'
  })

  it('shows the member message instead of the children', () => {
    render(
      <AdminOnly>
        <div>secret</div>
      </AdminOnly>,
    )
    expect(screen.queryByText('secret')).not.toBeInTheDocument()
    expect(screen.getByText('users.adminOnly')).toBeInTheDocument()
    expect(screen.getByText('users.adminOnlyDesc')).toBeInTheDocument()
  })

  it('renders the children for an administrator', () => {
    mockAuth.state.user.role = 'admin'
    render(
      <AdminOnly>
        <div>secret</div>
      </AdminOnly>,
    )
    expect(screen.getByText('secret')).toBeInTheDocument()
    expect(screen.queryByText('users.adminOnly')).not.toBeInTheDocument()
  })

  it('renders the provided fallback instead of the default card', () => {
    render(
      <AdminOnly fallback={<div>custom fallback</div>}>
        <div>secret</div>
      </AdminOnly>,
    )
    expect(screen.getByText('custom fallback')).toBeInTheDocument()
    expect(screen.queryByText('secret')).not.toBeInTheDocument()
  })
})
