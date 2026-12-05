'use client'

import { useState } from 'react'
import { useAuth } from '@/lib/hooks/use-auth'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { AlertCircle } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'

// Must match the backend account policy (api/setup_service.py).
const MIN_PASSWORD_LENGTH = 8
const USERNAME_PATTERN = /^[a-z0-9_.-]{3,64}$/

export function SetupForm() {
  const { t } = useTranslation()
  const { setup, isLoading, error } = useAuth()
  const [token, setToken] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [validationError, setValidationError] = useState<string | null>(null)

  const displayedError = validationError ?? error

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setValidationError(null)

    // The backend trims and lowercases usernames before applying this policy.
    const normalizedUsername = username.trim().toLowerCase()
    if (!USERNAME_PATTERN.test(normalizedUsername)) {
      setValidationError('auth.usernameInvalid')
      return
    }

    if (password.length < MIN_PASSWORD_LENGTH) {
      setValidationError('auth.passwordTooShort')
      return
    }

    if (password !== confirmPassword) {
      setValidationError('auth.passwordsDoNotMatch')
      return
    }

    try {
      await setup(token.trim(), username.trim(), password)
    } catch (error) {
      console.error('Unhandled error during setup:', error)
      // The auth store handles the expected failures; this catches the rest.
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md border-t-4 border-warn">
        <CardHeader className="text-center">
          <CardTitle>{t('auth.setupTitle')}</CardTitle>
          <CardDescription>
            {t('auth.setupDesc')}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <Input
                type="text"
                autoComplete="off"
                aria-label={t('auth.setupToken')}
                placeholder={t('auth.setupTokenPlaceholder')}
                value={token}
                onChange={(e) => setToken(e.target.value)}
                disabled={isLoading}
              />
            </div>

            <div>
              <Input
                type="text"
                autoComplete="username"
                aria-label={t('auth.username')}
                placeholder={t('auth.usernamePlaceholder')}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                disabled={isLoading}
              />
            </div>

            <div>
              <Input
                type="password"
                autoComplete="new-password"
                aria-label={t('auth.password')}
                placeholder={t('auth.passwordPlaceholder')}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={isLoading}
              />
            </div>

            <div>
              <Input
                type="password"
                autoComplete="new-password"
                aria-label={t('auth.confirmPassword')}
                placeholder={t('auth.confirmPassword')}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                disabled={isLoading}
              />
            </div>

            {displayedError && (
              <div className="flex items-center gap-2 text-destructive text-sm">
                <AlertCircle className="h-4 w-4" />
                {t(displayedError)}
              </div>
            )}

            <Button
              type="submit"
              className="w-full"
              disabled={
                isLoading ||
                !token.trim() ||
                !username.trim() ||
                !password ||
                !confirmPassword
              }
            >
              {isLoading ? t('auth.creatingAdmin') : t('auth.createAdmin')}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
