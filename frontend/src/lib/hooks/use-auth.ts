'use client'

import { useAuthStore } from '@/lib/stores/auth-store'
import { useRouter } from 'next/navigation'
import { useEffect } from 'react'

export function useAuth() {
  const router = useRouter()
  const {
    isAuthenticated,
    isLoading,
    user,
    needsSetup,
    login,
    setup,
    logout,
    checkAuth,
    checkAuthRequired,
    error,
    hasHydrated,
    authRequired
  } = useAuthStore()

  useEffect(() => {
    // Only check auth after the store has hydrated from localStorage
    if (hasHydrated) {
      // First check whether the installation needs its first account
      if (authRequired === null) {
        checkAuthRequired()
          .then(({ needsSetup: setupRequired }) => {
            // If setup is done, validate any persisted session
            if (!setupRequired) {
              checkAuth()
            }
          })
          .catch(() => {
            // checkAuthRequired already recorded the connection error
          })
      } else if (authRequired) {
        checkAuth()
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasHydrated, authRequired])

  const redirectAfterLogin = () => {
    // Check if there's a stored redirect path
    const redirectPath = sessionStorage.getItem('redirectAfterLogin')
    if (redirectPath) {
      sessionStorage.removeItem('redirectAfterLogin')
      router.push(redirectPath)
    } else {
      router.push('/notebooks')
    }
  }

  const handleLogin = async (username: string, password: string) => {
    const success = await login(username, password)
    if (success) {
      redirectAfterLogin()
    }
    return success
  }

  const handleSetup = async (token: string, username: string, password: string) => {
    const success = await setup(token, username, password)
    if (success) {
      redirectAfterLogin()
    }
    return success
  }

  const handleLogout = async () => {
    await logout()
    router.push('/login')
  }

  return {
    isAuthenticated,
    user,
    needsSetup,
    isLoading: isLoading || !hasHydrated, // Treat lack of hydration as loading
    error,
    login: handleLogin,
    setup: handleSetup,
    logout: handleLogout
  }
}
