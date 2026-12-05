'use client'

import { useState } from 'react'
import { ChevronUp, KeyRound, LogOut, User } from 'lucide-react'

import { ChangePasswordDialog } from '@/components/auth/ChangePasswordDialog'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuth } from '@/lib/hooks/use-auth'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useAuthStore } from '@/lib/stores/auth-store'
import { cn } from '@/lib/utils'

interface UserMenuProps {
  collapsed?: boolean
  onNavigate?: () => void
}

export function UserMenu({ collapsed = false, onNavigate }: UserMenuProps) {
  const { t } = useTranslation()
  const { logout } = useAuth()
  const user = useAuthStore((state) => state.user)
  const [changeOpen, setChangeOpen] = useState(false)

  if (!user) return null

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="outline"
            className={cn(
              'w-full gap-2 sidebar-menu-item',
              collapsed ? 'justify-center px-2' : 'justify-start',
            )}
            aria-label={t('auth.account')}
          >
            <User className="h-4 w-4" />
            {!collapsed && (
              <>
                <span className="truncate">{user.username}</span>
                <ChevronUp className="ml-auto h-4 w-4 opacity-60" />
              </>
            )}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align={collapsed ? 'start' : 'end'}
          side={collapsed ? 'right' : 'top'}
          className="w-56"
        >
          <DropdownMenuLabel className="truncate">
            {user.username}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setChangeOpen(true)}>
            <KeyRound className="h-4 w-4" />
            {t('auth.changePassword')}
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={() => {
              onNavigate?.()
              void logout()
            }}
          >
            <LogOut className="h-4 w-4" />
            {t('common.signOut')}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ChangePasswordDialog open={changeOpen} onOpenChange={setChangeOpen} />
    </>
  )
}
