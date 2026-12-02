'use client'

import type { ReactNode } from 'react'
import { ShieldAlert } from 'lucide-react'

import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'

interface AdminOnlyProps {
  children: ReactNode
  fallback?: ReactNode
}

/**
 * Presentational guard for administrator-only screens.
 *
 * This is a UX courtesy, not an authorization boundary: the API enforces the
 * administrator role on every route these screens use. Members see an
 * explanatory card instead of the page body.
 */
export function AdminOnly({ children, fallback }: AdminOnlyProps) {
  const user = useAuthStore((state) => state.user)
  const { t } = useTranslation()

  if (user?.role === 'admin') {
    return <>{children}</>
  }

  if (fallback !== undefined) {
    return <>{fallback}</>
  }

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="p-6">
        <div className="max-w-2xl">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ShieldAlert className="h-5 w-5 text-muted-foreground" />
                {t('users.adminOnly')}
              </CardTitle>
              <CardDescription>{t('users.adminOnlyDesc')}</CardDescription>
            </CardHeader>
          </Card>
        </div>
      </div>
    </div>
  )
}
