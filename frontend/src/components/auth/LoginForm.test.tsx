import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { LoginForm } from './LoginForm'

const mocks = vi.hoisted(() => ({
  store: {
    needsSetup: false,
    authRequired: true as boolean | null,
    hasHydrated: true,
    isAuthenticated: false,
    checkAuthRequired: vi.fn(),
  },
  auth: {
    login: vi.fn(),
    setup: vi.fn(),
    isLoading: false,
    error: null as string | null,
  },
}))

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))
vi.mock('@/lib/hooks/use-auth', () => ({
  useAuth: () => mocks.auth,
}))
vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: () => mocks.store,
}))

describe('LoginForm', () => {
  beforeEach(() => {
    mocks.store.needsSetup = false
    mocks.store.authRequired = true
    mocks.store.hasHydrated = true
    mocks.store.isAuthenticated = false
    mocks.store.checkAuthRequired.mockResolvedValue({ needsSetup: false })
    mocks.auth.error = null
  })

  it('asks for a username and a password', () => {
    render(<LoginForm />)
    expect(screen.getByPlaceholderText('auth.usernamePlaceholder')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('auth.passwordPlaceholder')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'auth.signIn' })).toBeInTheDocument()
  })

  it('renders the setup form when the installation needs setup', () => {
    mocks.store.needsSetup = true
    render(<LoginForm />)

    expect(screen.getByPlaceholderText('auth.setupTokenPlaceholder')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('auth.confirmPassword')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'auth.createAdmin' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'auth.signIn' })).not.toBeInTheDocument()
  })
})
