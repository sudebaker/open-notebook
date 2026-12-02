import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { getApiUrl } from '@/lib/config'

export interface AuthUser {
  id: string
  username: string
  role: 'admin' | 'member'
  status: 'active' | 'disabled'
}

interface AuthResponse {
  token: string
  user: AuthUser
}

interface AuthStatusResponse {
  needs_setup?: boolean
}

interface AuthState {
  isAuthenticated: boolean
  token: string | null
  user: AuthUser | null
  needsSetup: boolean
  isLoading: boolean
  error: string | null
  lastAuthCheck: number | null
  isCheckingAuth: boolean
  hasHydrated: boolean
  authRequired: boolean | null
  setHasHydrated: (state: boolean) => void
  checkAuthRequired: () => Promise<{ needsSetup: boolean }>
  login: (username: string, password: string) => Promise<boolean>
  setup: (token: string, username: string, password: string) => Promise<boolean>
  logout: () => Promise<void>
  checkAuth: () => Promise<boolean>
}

// Errors are stored as translation keys so the UI stays localised; the store
// itself has no access to the translation hook.
const INVALID_CREDENTIALS = 'auth.invalidCredentials'
const SETUP_TOKEN_INVALID = 'auth.setupTokenInvalid'
const CONNECTION_ERROR = 'auth.connectErrorHint'
const TOO_MANY_ATTEMPTS = 'auth.tooManyAttempts'

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      isAuthenticated: false,
      token: null,
      user: null,
      needsSetup: false,
      isLoading: false,
      error: null,
      lastAuthCheck: null,
      isCheckingAuth: false,
      hasHydrated: false,
      authRequired: null,

      setHasHydrated: (state: boolean) => {
        set({ hasHydrated: state })
      },

      checkAuthRequired: async () => {
        try {
          const apiUrl = await getApiUrl()

          // Deliberately raw fetch (not apiClient): this is a public pre-login
          // probe, so the interceptors must not attach a stale token or
          // hard-redirect on a failure.
          const response = await fetch(`${apiUrl}/api/auth/status`, {
            method: 'GET',
            headers: { 'Cache-Control': 'no-store' },
            cache: 'no-store',
          })

          if (!response.ok) {
            throw new Error(`Auth status request failed (${response.status})`)
          }

          const data = (await response.json()) as AuthStatusResponse
          const needsSetup = data.needs_setup === true

          if (needsSetup) {
            // No account exists yet, so any persisted session is stale.
            set({
              needsSetup,
              authRequired: true,
              isAuthenticated: false,
              token: null,
              user: null,
              lastAuthCheck: null,
              error: null,
            })
          } else {
            set({ needsSetup, authRequired: true, error: null })
          }

          return { needsSetup }
        } catch (error) {
          console.error('Failed to check auth status:', error)
          // Leave authRequired unknown so the login screen can show the
          // connection-error card instead of guessing.
          set({ error: CONNECTION_ERROR, authRequired: null })
          throw error
        }
      },

      login: async (username: string, password: string) => {
        set({ isLoading: true, error: null })
        try {
          const apiUrl = await getApiUrl()

          // Raw fetch: a wrong password must not be turned into a global
          // logout/redirect by the apiClient 401 interceptor.
          const response = await fetch(`${apiUrl}/api/auth/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password }),
          })

          if (!response.ok) {
            // Deliberately generic for credential failures: unknown user,
            // wrong password and disabled accounts all look the same to the
            // client. Rate limiting is safe to name because it does not reveal
            // whether the account exists.
            set({
              isLoading: false,
              error: response.status === 429 ? TOO_MANY_ATTEMPTS : INVALID_CREDENTIALS,
              isAuthenticated: false,
              token: null,
              user: null,
            })
            return false
          }

          const data = (await response.json()) as AuthResponse
          set({
            token: data.token,
            user: data.user,
            isAuthenticated: true,
            needsSetup: false,
            isLoading: false,
            lastAuthCheck: Date.now(),
            error: null,
          })
          return true
        } catch (error) {
          console.error('Network error during login:', error)
          set({
            isLoading: false,
            error: CONNECTION_ERROR,
            isAuthenticated: false,
            token: null,
            user: null,
          })
          return false
        }
      },

      setup: async (token: string, username: string, password: string) => {
        set({ isLoading: true, error: null })
        try {
          const apiUrl = await getApiUrl()

          // Raw fetch for the same reason as login: the request carries the
          // one-time setup token, not a session, and failures are local.
          const response = await fetch(`${apiUrl}/api/auth/setup`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token, username, password }),
          })

          if (!response.ok) {
            // 400 covers both username-policy and password-policy failures;
            // SetupForm validates both client-side, so the API's 400 is
            // surfaced only as a generic error.
            const errorKey =
              response.status === 403 || response.status === 409
                ? SETUP_TOKEN_INVALID
                : 'common.error'
            set({
              isLoading: false,
              error: errorKey,
              isAuthenticated: false,
              token: null,
              user: null,
            })
            return false
          }

          const data = (await response.json()) as AuthResponse
          set({
            token: data.token,
            user: data.user,
            isAuthenticated: true,
            needsSetup: false,
            isLoading: false,
            lastAuthCheck: Date.now(),
            error: null,
          })
          return true
        } catch (error) {
          console.error('Network error during setup:', error)
          set({
            isLoading: false,
            error: CONNECTION_ERROR,
            isAuthenticated: false,
            token: null,
            user: null,
          })
          return false
        }
      },

      logout: async () => {
        const { token } = get()

        if (token) {
          try {
            const apiUrl = await getApiUrl()
            await fetch(`${apiUrl}/api/auth/logout`, {
              method: 'POST',
              headers: { Authorization: `Bearer ${token}` },
            })
          } catch (error) {
            // Logout is best-effort: a network failure must still clear the
            // local session.
            console.error('Failed to revoke session:', error)
          }
        }

        set({
          isAuthenticated: false,
          token: null,
          user: null,
          error: null,
          lastAuthCheck: null,
          isCheckingAuth: false,
        })
      },

      checkAuth: async () => {
        const { token, lastAuthCheck, isCheckingAuth, isAuthenticated } = get()

        // If already checking, return current auth state
        if (isCheckingAuth) {
          return isAuthenticated
        }

        // If no token, not authenticated
        if (!token) {
          set({ isAuthenticated: false, user: null })
          return false
        }

        // If we checked recently (within 30 seconds) and are authenticated, skip
        const now = Date.now()
        if (isAuthenticated && lastAuthCheck && now - lastAuthCheck < 30000) {
          return true
        }

        set({ isCheckingAuth: true })

        try {
          const apiUrl = await getApiUrl()

          // Raw fetch: a 401 here must update store state, not trigger the
          // interceptor's storage-clear/redirect.
          const response = await fetch(`${apiUrl}/api/auth/me`, {
            method: 'GET',
            headers: { Authorization: `Bearer ${token}` },
            cache: 'no-store',
          })

          if (response.ok) {
            // A logout (or a newer login) may have replaced the session while
            // this request was in flight. Never resurrect a session that is no
            // longer in the store.
            const currentToken = get().token
            if (!currentToken || currentToken !== token) {
              set({ isCheckingAuth: false })
              return false
            }

            const user = (await response.json()) as AuthUser
            set({
              isAuthenticated: true,
              user,
              lastAuthCheck: now,
              isCheckingAuth: false,
              error: null,
            })
            return true
          }

          if (response.status === 401) {
            set({
              isAuthenticated: false,
              token: null,
              user: null,
              lastAuthCheck: null,
              isCheckingAuth: false,
            })
          } else {
            // A transient server error should not discard a session that the
            // server has not explicitly rejected.
            set({ isCheckingAuth: false })
          }
          return false
        } catch (error) {
          console.error('checkAuth error:', error)
          // Keep the token on a network error so a temporary outage does not
          // sign the user out; the next check can validate it again.
          set({ isCheckingAuth: false })
          return false
        }
      },
    }),
    {
      name: 'auth-storage',
      partialize: (state) => ({
        token: state.token,
        user: state.user,
        isAuthenticated: state.isAuthenticated,
      }),
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true)
      },
    },
  ),
)
