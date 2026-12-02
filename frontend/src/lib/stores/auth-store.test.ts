import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuthStore, type AuthUser } from './auth-store'

const user = {
  id: 'user:1',
  username: 'alice',
  role: 'admin',
  status: 'active',
} satisfies AuthUser

describe('auth store', () => {
  beforeEach(() => {
    useAuthStore.setState({
      isAuthenticated: false,
      token: null,
      user: null,
      needsSetup: false,
      error: null,
      isLoading: false,
    })
    vi.restoreAllMocks()
  })

  it('stores the token and user after login', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ token: 'session-token', user }),
    }))
    expect(await useAuthStore.getState().login('alice', 'pw')).toBe(true)
    expect(useAuthStore.getState().token).toBe('session-token')
    expect(useAuthStore.getState().user).toEqual(user)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('reports needsSetup from /auth/status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ needs_setup: true }),
    }))
    expect(await useAuthStore.getState().checkAuthRequired()).toEqual({ needsSetup: true })
    expect(useAuthStore.getState().needsSetup).toBe(true)
  })

  it('clears the session on logout', async () => {
    useAuthStore.setState({ token: 'session-token', user, isAuthenticated: true })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) }))
    await useAuthStore.getState().logout()
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
  })
})
