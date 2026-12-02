import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { LoginForm } from './LoginForm'

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))
vi.mock('@/lib/hooks/use-auth', () => ({
  useAuth: () => ({ login: vi.fn(), isLoading: false, error: null }),
}))
vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: () => ({
    needsSetup: false,
    authRequired: true,
    hasHydrated: true,
    isAuthenticated: false,
    checkAuthRequired: vi.fn().mockResolvedValue({ needsSetup: false }),
  }),
}))

describe('LoginForm', () => {
  it('asks for a username and a password', () => {
    render(<LoginForm />)
    expect(screen.getByPlaceholderText('auth.usernamePlaceholder')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('auth.passwordPlaceholder')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'auth.signIn' })).toBeInTheDocument()
  })
})
