'use client'

import { AppShell } from '@/components/layout/AppShell'
import { AdminOnly } from '@/components/auth/AdminOnly'
import { UsersManager } from '@/components/settings/UsersManager'

export default function UsersPage() {
  return (
    <AppShell>
      <AdminOnly>
        <UsersManager />
      </AdminOnly>
    </AppShell>
  )
}
