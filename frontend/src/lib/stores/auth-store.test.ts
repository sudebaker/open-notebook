import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuthStore, type AuthUser } from './auth-store'

const user = {
  id: 'user:1',
  username: 'alice',
  role: 'admin',
  status: 'active',
} satisfies AuthUser

type MockResponse = {
  ok: boolean
  status: number
  json: () => Promise<unknown>
}

const configResponse: MockResponse = {
  ok: true,
  status: 200,
  json: async () => ({}),
}

function stubFetch(responder: (url: string) => MockResponse) {
  const fetchMock = vi.fn((input: unknown) => {
    const url = String(input)

    // Let the runtime-config resolution succeed regardless of the auth case.
    if (url.endsWith('/config') || url.endsWith('/api/config')) {
      return Promise.resolve(configResponse)
    }

    return Promise.resolve(responder(url))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('auth store', () => {
  beforeEach(() => {
    useAuthStore.setState({
      isAuthenticated: false,
      token: null,
      user: null,
      needsSetup: false,
      error: null,
      isLoading: false,
      isCheckingAuth: false,
      lastAuthCheck: null,
    })
    vi.restoreAllMocks()
  })

  it('stores the token and user after login', async () => {
    stubFetch(() => ({
      ok: true,
      status: 200,
      json: async () => ({ token: 'session-token', user }),
    }))
    expect(await useAuthStore.getState().login('alice', 'pw')).toBe(true)
    expect(useAuthStore.getState().token).toBe('session-token')
    expect(useAuthStore.getState().user).toEqual(user)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('uses one generic error for failed logins', async () => {
    stubFetch(() => ({
      ok: false,
      status: 401,
      json: async () => ({ detail: 'Invalid username or password' }),
    }))
    expect(await useAuthStore.getState().login('alice', 'wrong')).toBe(false)
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().error).toBe('auth.invalidCredentials')
  })

  it('names rate limiting on a 429 without revealing the account', async () => {
    stubFetch(() => ({
      ok: false,
      status: 429,
      json: async () => ({ detail: 'Too many login attempts' }),
    }))
    expect(await useAuthStore.getState().login('alice', 'wrong')).toBe(false)
    expect(useAuthStore.getState().error).toBe('auth.tooManyAttempts')
  })

  it('stores the session after setup succeeds', async () => {
    stubFetch(() => ({
      ok: true,
      status: 201,
      json: async () => ({ token: 'setup-token', user }),
    }))
    expect(await useAuthStore.getState().setup('setup-token', 'alice', 'long-password')).toBe(true)
    expect(useAuthStore.getState().token).toBe('setup-token')
    expect(useAuthStore.getState().user).toEqual(user)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
    expect(useAuthStore.getState().needsSetup).toBe(false)
  })

  it('reports needsSetup from /auth/status', async () => {
    stubFetch(() => ({
      ok: true,
      status: 200,
      json: async () => ({ needs_setup: true }),
    }))
    expect(await useAuthStore.getState().checkAuthRequired()).toEqual({ needsSetup: true })
    expect(useAuthStore.getState().needsSetup).toBe(true)
  })

  it('clears a stale session on a 401 from /auth/me', async () => {
    useAuthStore.setState({ token: 'stale-token', user, isAuthenticated: true })
    stubFetch(() => ({
      ok: false,
      status: 401,
      json: async () => ({ detail: 'Invalid or expired session' }),
    }))
    expect(await useAuthStore.getState().checkAuth()).toBe(false)
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
  })

  it('does not resurrect a session cleared while /auth/me is in flight', async () => {
    let resolveMe: (response: MockResponse) => void = () => {}
    let markMeStarted: () => void = () => {}
    const meStarted = new Promise<void>((resolve) => {
      markMeStarted = resolve
    })
    const meResponse = new Promise<MockResponse>((resolve) => {
      resolveMe = resolve
    })

    const fetchMock = vi.fn((input: unknown): Promise<MockResponse> => {
      const url = String(input)
      if (url.endsWith('/config') || url.endsWith('/api/config')) {
        return Promise.resolve(configResponse)
      }
      if (url.endsWith('/api/auth/me')) {
        markMeStarted()
        return meResponse
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({}) })
    })
    vi.stubGlobal('fetch', fetchMock)

    useAuthStore.setState({ token: 'old-token', user, isAuthenticated: true })

    const checkPromise = useAuthStore.getState().checkAuth()
    await meStarted
    await useAuthStore.getState().logout()

    resolveMe({ ok: true, status: 200, json: async () => ({ ...user, username: 'other' }) })

    expect(await checkPromise).toBe(false)
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().user).toBeNull()
  })

  it('clears the session on logout', async () => {
    useAuthStore.setState({ token: 'session-token', user, isAuthenticated: true })
    stubFetch(() => ({ ok: true, status: 200, json: async () => ({}) }))
    await useAuthStore.getState().logout()
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
  })
})
