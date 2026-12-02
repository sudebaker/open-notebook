'use client'

import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, Loader2, Plus, RefreshCw } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useAuthStore } from '@/lib/stores/auth-store'
import {
  createUser,
  deleteUser,
  listUsers,
  resetUserPassword,
  revokeUserSessions,
  updateUser,
} from '@/lib/api/users'
import type {
  CreateUserPayload,
  User,
  UserRole,
  UpdateUserPayload,
} from '@/lib/api/users'

export const USERS_QUERY_KEY = ['users'] as const

const MIN_PASSWORD_LENGTH = 8

function errorStatus(error: unknown): number | undefined {
  return (error as { response?: { status?: number } })?.response?.status
}

function errorDetail(error: unknown): string | undefined {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response
    ?.data?.detail
  return typeof detail === 'string' ? detail : undefined
}

/**
 * Turn a rejected account mutation into a message a human can act on.
 *
 * 409 and the delete-yourself 400 are expected refusals from the backend, so
 * they get dedicated copy. Anything else falls back to a generic request
 * failure rather than leaking a raw server string.
 */
function describeUserError(
  error: unknown,
  translate: (key: string) => string,
): string {
  const status = errorStatus(error)
  if (status === 409) {
    const detail = errorDetail(error)
    // Create answers 409 for a duplicate username; role/status changes answer
    // 409 when the last active administrator would disappear. They are very
    // different problems and must not share one message.
    if (detail && /username already exists/i.test(detail)) {
      return translate('users.usernameTaken')
    }
    if (detail && /last active administrator/i.test(detail)) {
      return translate('users.lastAdminError')
    }
    return translate('users.requestFailed')
  }
  if (status === 400) {
    const detail = errorDetail(error)
    if (detail && /own account/i.test(detail)) {
      return translate('users.selfDeleteError')
    }
    return translate('users.requestFailed')
  }
  if (status === 403) {
    return translate('users.adminOnlyDesc')
  }
  return translate('users.requestFailed')
}

function formatCreated(value: string | null, locale: string): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString(locale)
}

export function UsersManager() {
  const { t, language } = useTranslation()
  const { toast } = useToast()
  const queryClient = useQueryClient()
  const currentUser = useAuthStore((state) => state.user)

  const { data: users, isLoading, isError, refetch } = useQuery({
    queryKey: USERS_QUERY_KEY,
    queryFn: listUsers,
  })

  const [pageError, setPageError] = useState<string | null>(null)
  const [dialogError, setDialogError] = useState<string | null>(null)

  const [createOpen, setCreateOpen] = useState(false)
  const [createUsername, setCreateUsername] = useState('')
  const [createPassword, setCreatePassword] = useState('')
  const [createRole, setCreateRole] = useState<UserRole>('member')

  const [resetTarget, setResetTarget] = useState<User | null>(null)
  const [newPassword, setNewPassword] = useState('')

  const [deleteTarget, setDeleteTarget] = useState<User | null>(null)

  const describeError = (error: unknown) => describeUserError(error, (key) => t(key))

  const invalidateUsers = () => {
    queryClient.invalidateQueries({ queryKey: USERS_QUERY_KEY })
  }

  const createMutation = useMutation({
    mutationFn: (payload: CreateUserPayload) => createUser(payload),
    onSuccess: () => {
      invalidateUsers()
      setCreateOpen(false)
      setCreateUsername('')
      setCreatePassword('')
      setCreateRole('member')
      setDialogError(null)
      toast({ title: t('common.success') })
    },
    onError: (error: unknown) => setDialogError(describeError(error)),
  })

  const updateMutation = useMutation({
    mutationFn: ({
      userId,
      payload,
    }: {
      userId: string
      payload: UpdateUserPayload
    }) => updateUser(userId, payload),
    onSuccess: () => {
      invalidateUsers()
      setPageError(null)
      toast({ title: t('common.success') })
    },
    onError: (error: unknown) => setPageError(describeError(error)),
  })

  const resetMutation = useMutation({
    mutationFn: ({
      userId,
      password,
    }: {
      userId: string
      password: string
    }) => resetUserPassword(userId, password),
    onSuccess: () => {
      invalidateUsers()
      setResetTarget(null)
      setNewPassword('')
      setDialogError(null)
      toast({ title: t('common.success') })
    },
    onError: (error: unknown) => setDialogError(describeError(error)),
  })

  const revokeMutation = useMutation({
    mutationFn: (userId: string) => revokeUserSessions(userId),
    onSuccess: () => {
      setPageError(null)
      toast({ title: t('common.success') })
    },
    onError: (error: unknown) => setPageError(describeError(error)),
  })

  const deleteMutation = useMutation({
    mutationFn: (userId: string) => deleteUser(userId),
    onSuccess: () => {
      invalidateUsers()
      setDeleteTarget(null)
      setPageError(null)
      toast({ title: t('common.success') })
    },
    onError: (error: unknown) => {
      // The confirmation dialog has no room for an explanation, so surface the
      // refusal on the page instead of leaving a silent modal.
      setDeleteTarget(null)
      setPageError(describeError(error))
    },
  })

  const openCreateDialog = () => {
    setCreateUsername('')
    setCreatePassword('')
    setCreateRole('member')
    setDialogError(null)
    setCreateOpen(true)
  }

  const openResetDialog = (user: User) => {
    setNewPassword('')
    setDialogError(null)
    setResetTarget(user)
  }

  const handleCreate = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setDialogError(null)
    const username = createUsername.trim()
    if (!username || createPassword.length < MIN_PASSWORD_LENGTH) {
      return
    }
    createMutation.mutate({ username, password: createPassword, role: createRole })
  }

  const handleReset = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setDialogError(null)
    if (!resetTarget || newPassword.length < MIN_PASSWORD_LENGTH) {
      return
    }
    resetMutation.mutate({ userId: resetTarget.id, password: newPassword })
  }

  const handleRoleChange = (user: User, role: string) => {
    if (role === user.role) return
    setPageError(null)
    updateMutation.mutate({
      userId: user.id,
      payload: { role: role as UserRole },
    })
  }

  const handleToggleStatus = (user: User) => {
    setPageError(null)
    updateMutation.mutate({
      userId: user.id,
      payload: { status: user.status === 'active' ? 'disabled' : 'active' },
    })
  }

  const rows = users ?? []
  const isSelf = (user: User) => user.id === currentUser?.id

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="p-6 space-y-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight">
              {t('users.title')}
            </h1>
            <p className="text-muted-foreground mt-1">{t('users.description')}</p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              aria-label={t('common.refresh')}
              onClick={() => refetch()}
            >
              <RefreshCw className="h-4 w-4" />
            </Button>
            <Button onClick={openCreateDialog}>
              <Plus className="h-4 w-4" />
              {t('users.addUser')}
            </Button>
          </div>
        </div>

        {pageError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle className="flex items-center justify-between gap-3">
              {t('common.error')}
              <button
                type="button"
                aria-label={t('common.close')}
                onClick={() => setPageError(null)}
                className="rounded-sm opacity-70 hover:opacity-100"
              >
                ×
              </button>
            </AlertTitle>
            <AlertDescription>{pageError}</AlertDescription>
          </Alert>
        )}

        {isLoading ? (
          <div className="flex items-center justify-center min-h-[40vh]">
            <LoadingSpinner size="lg" />
          </div>
        ) : isError ? (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>{t('users.loadFailed')}</AlertTitle>
            <AlertDescription className="flex flex-col gap-3">
              <span>{t('users.loadFailedDesc')}</span>
              <Button variant="outline" size="sm" onClick={() => refetch()}>
                {t('common.retry')}
              </Button>
            </AlertDescription>
          </Alert>
        ) : rows.length === 0 ? (
          <div className="rounded-lg border border-dashed p-10 text-center">
            <p className="text-sm text-muted-foreground">{t('users.noUsers')}</p>
          </div>
        ) : (
          <div className="rounded-md border overflow-x-auto">
            <table className="w-full min-w-[820px] text-sm">
              <thead className="bg-muted/40">
                <tr className="border-b">
                  <th className="h-11 px-4 text-left align-middle font-medium text-muted-foreground">
                    {t('users.username')}
                  </th>
                  <th className="h-11 px-4 text-left align-middle font-medium text-muted-foreground">
                    {t('users.role')}
                  </th>
                  <th className="h-11 px-4 text-left align-middle font-medium text-muted-foreground">
                    {t('users.status')}
                  </th>
                  <th className="h-11 px-4 text-left align-middle font-medium text-muted-foreground">
                    {t('users.created')}
                  </th>
                  <th className="h-11 px-4 text-right align-middle font-medium text-muted-foreground">
                    {t('users.actions')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((user) => (
                  <tr key={user.id} className="border-b last:border-0">
                    <td className="px-4 py-3 font-medium">{user.username}</td>
                    <td className="px-4 py-3">
                      <Select
                        value={user.role}
                        onValueChange={(role) => handleRoleChange(user, role)}
                        disabled={updateMutation.isPending || isSelf(user)}
                      >
                        <SelectTrigger
                          size="sm"
                          className="w-36"
                          aria-label={`${t('users.role')}: ${user.username}`}
                        >
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="admin">{t('users.admin')}</SelectItem>
                          <SelectItem value="member">{t('users.member')}</SelectItem>
                        </SelectContent>
                      </Select>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={user.status === 'active' ? 'default' : 'secondary'}>
                        {user.status === 'active'
                          ? t('users.active')
                          : t('users.disabled')}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {formatCreated(user.created, language)}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap items-center justify-end gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`${t('users.resetPassword')}: ${user.username}`}
                          onClick={() => openResetDialog(user)}
                        >
                          {t('users.resetPassword')}
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`${t('users.revokeSessions')}: ${user.username}`}
                          onClick={() => revokeMutation.mutate(user.id)}
                          disabled={revokeMutation.isPending}
                        >
                          {t('users.revokeSessions')}
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`${
                            user.status === 'active'
                              ? t('users.disable')
                              : t('users.enable')
                          }: ${user.username}`}
                          onClick={() => handleToggleStatus(user)}
                          disabled={updateMutation.isPending || isSelf(user)}
                        >
                          {user.status === 'active'
                            ? t('users.disable')
                            : t('users.enable')}
                        </Button>
                        <Button
                          variant="destructive"
                          size="sm"
                          aria-label={`${t('users.deleteUser')}: ${user.username}`}
                          onClick={() => setDeleteTarget(user)}
                        >
                          {t('users.deleteUser')}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Dialog
        open={createOpen}
        onOpenChange={(open) => {
          if (!open) {
            setCreateOpen(false)
            setDialogError(null)
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('users.addUser')}</DialogTitle>
            <DialogDescription>{t('users.createUserHint')}</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreate} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="new-user-username">{t('users.username')}</Label>
              <Input
                id="new-user-username"
                value={createUsername}
                onChange={(event) => setCreateUsername(event.target.value)}
                autoComplete="off"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="new-user-password">{t('auth.password')}</Label>
              <Input
                id="new-user-password"
                type="password"
                value={createPassword}
                onChange={(event) => setCreatePassword(event.target.value)}
                autoComplete="new-password"
                required
              />
              <p className="text-xs text-muted-foreground">{t('users.passwordHint')}</p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="new-user-role">{t('users.role')}</Label>
              <Select
                value={createRole}
                onValueChange={(role) => setCreateRole(role as UserRole)}
              >
                <SelectTrigger id="new-user-role" type="button" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="admin">{t('users.admin')}</SelectItem>
                  <SelectItem value="member">{t('users.member')}</SelectItem>
                </SelectContent>
              </Select>
            </div>
            {dialogError && (
              <Alert variant="destructive">
                <AlertCircle className="h-4 w-4" />
                <AlertDescription>{dialogError}</AlertDescription>
              </Alert>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setCreateOpen(false)}
              >
                {t('common.cancel')}
              </Button>
              <Button
                type="submit"
                disabled={
                  createMutation.isPending ||
                  !createUsername.trim() ||
                  createPassword.length < MIN_PASSWORD_LENGTH
                }
              >
                {createMutation.isPending && (
                  <Loader2 className="h-4 w-4 animate-spin" />
                )}
                {t('common.add')}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={resetTarget !== null}
        onOpenChange={(open) => {
          if (!open) {
            setResetTarget(null)
            setNewPassword('')
            setDialogError(null)
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('users.resetPassword')}</DialogTitle>
            <DialogDescription>
              {resetTarget
                ? t('users.resetPasswordDesc', { username: resetTarget.username })
                : t('users.resetPassword')}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleReset} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="reset-user-password">{t('users.newPassword')}</Label>
              <Input
                id="reset-user-password"
                type="password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                autoComplete="new-password"
                required
              />
              <p className="text-xs text-muted-foreground">{t('users.passwordHint')}</p>
            </div>
            {dialogError && (
              <Alert variant="destructive">
                <AlertCircle className="h-4 w-4" />
                <AlertDescription>{dialogError}</AlertDescription>
              </Alert>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setResetTarget(null)}
              >
                {t('common.cancel')}
              </Button>
              <Button
                type="submit"
                disabled={
                  resetMutation.isPending || newPassword.length < MIN_PASSWORD_LENGTH
                }
              >
                {resetMutation.isPending && (
                  <Loader2 className="h-4 w-4 animate-spin" />
                )}
                {t('common.save')}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
        title={t('users.deleteUser')}
        description={
          deleteTarget
            ? t('users.deleteConfirm', { username: deleteTarget.username })
            : t('users.deleteConfirm', { username: '' })
        }
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deleteMutation.isPending}
        onConfirm={() => {
          if (deleteTarget) deleteMutation.mutate(deleteTarget.id)
        }}
      />
    </div>
  )
}
