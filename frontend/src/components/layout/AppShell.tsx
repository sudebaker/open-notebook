'use client'

import { useEffect, useState } from 'react'
import { usePathname } from 'next/navigation'
import { Menu } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { ThemeToggle } from '@/components/common/ThemeToggle'
import { useTranslation } from '@/lib/hooks/use-translation'

import { AppSidebar } from './AppSidebar'
import { SetupBanner } from './SetupBanner'

interface AppShellProps {
  children: React.ReactNode
}

export function AppShell({ children }: AppShellProps) {
  const { t } = useTranslation()
  const pathname = usePathname()
  const [mobileOpen, setMobileOpen] = useState(false)

  // Close the drawer whenever navigation lands somewhere else.
  useEffect(() => {
    setMobileOpen(false)
  }, [pathname])

  useEffect(() => {
    if (!mobileOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [mobileOpen])

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Desktop navigation */}
      <div className="hidden shrink-0 lg:block">
        <AppSidebar />
      </div>

      {/* Mobile off-canvas navigation */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden"
          data-testid="mobile-sidebar-drawer"
        >
          <div
            className="absolute inset-0 bg-black/50"
            aria-hidden="true"
            onClick={() => setMobileOpen(false)}
          />
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t('common.appName')}
            className="absolute inset-y-0 left-0 w-64 shadow-xl"
          >
            <AppSidebar
              variant="drawer"
              onNavigate={() => setMobileOpen(false)}
            />
          </div>
        </div>
      )}

      <main className="relative flex-1 flex flex-col min-h-0 overflow-hidden">
        <div className="flex h-14 shrink-0 items-center gap-3 border-b px-4 lg:hidden">
          <Button
            variant="ghost"
            size="icon"
            aria-label={t('common.openMenu')}
            onClick={() => setMobileOpen(true)}
          >
            <Menu className="h-5 w-5" />
          </Button>
          <span className="font-display text-sm font-bold">
            {t('common.appName')}
          </span>
          <div className="ml-auto">
            <ThemeToggle iconOnly />
          </div>
        </div>
        <SetupBanner />
        {children}
      </main>
    </div>
  )
}
