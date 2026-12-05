import { useState } from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuthStore } from '@/lib/stores/auth-store'
import { ChangePasswordDialog } from './ChangePasswordDialog'

const changePasswordMock = vi.hoisted(() => vi.fn())
const toastMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/api/auth', () => ({ changePassword: changePasswordMock }))
vi.mock('@/lib/hooks/use-toast', () => ({
  useToast: () => ({ toast: toastMock }),
}))

function renderDialog(onOpenChange = vi.fn()) {
  render(<ChangePasswordDialog open onOpenChange={onOpenChange} />)
  return { onOpenChange }
}

function fillForm(current: string, next: string, confirm: string) {
  fireEvent.change(screen.getByLabelText('auth.currentPassword'), {
    target: { value: current },
  })
  fireEvent.change(screen.getByLabelText('auth.newPassword'), {
    target: { value: next },
  })
  fireEvent.change(screen.getByLabelText('auth.confirmPassword'), {
    target: { value: confirm },
  })
}

describe('ChangePasswordDialog', () => {
  beforeEach(() => {
    changePasswordMock.mockReset()
    toastMock.mockReset()
    useAuthStore.setState({ isAuthenticated: false, token: null, user: null })
  })

  it('keeps submit disabled until the form is valid', () => {
    renderDialog()
    const submit = screen.getByRole('button', { name: 'common.save' })

    expect(submit).toBeDisabled()

    fillForm('', 'new-secret', 'new-secret')
    expect(submit).toBeDisabled()

    fillForm('old-secret', 'short', 'short')
    expect(submit).toBeDisabled()

    fillForm('old-secret', 'new-secret', 'different')
    expect(submit).toBeDisabled()

    fillForm('old-secret', 'new-secret', 'new-secret')
    expect(submit).toBeEnabled()
  })

  it('accepts a 1024-character new password', async () => {
    changePasswordMock.mockResolvedValue(undefined)
    const { onOpenChange } = renderDialog()
    const maxPassword = 'a'.repeat(1024)

    fillForm('old-secret', maxPassword, maxPassword)
    const submit = screen.getByRole('button', { name: 'common.save' })
    expect(submit).toBeEnabled()

    fireEvent.click(submit)

    await waitFor(() => expect(changePasswordMock).toHaveBeenCalledTimes(1))
    expect(changePasswordMock.mock.calls[0][0].new_password).toHaveLength(1024)
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('rejects a 1025-character new password before calling the API', () => {
    const tooLongPassword = 'a'.repeat(1025)
    renderDialog()

    fillForm('old-secret', tooLongPassword, tooLongPassword)

    expect(screen.getByText('auth.passwordTooLong')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'common.save' })).toBeDisabled()
    expect(changePasswordMock).not.toHaveBeenCalled()
  })

  it('changes the password, toasts and closes', async () => {
    changePasswordMock.mockResolvedValue(undefined)
    useAuthStore.setState({
      isAuthenticated: true,
      token: 'token',
      user: { id: 'user:1', username: 'alice', role: 'member', status: 'active' },
    })
    const { onOpenChange } = renderDialog()

    fillForm('old-secret', 'new-secret', 'new-secret')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(changePasswordMock).toHaveBeenCalledWith({
        current_password: 'old-secret',
        new_password: 'new-secret',
      }),
    )
    expect(changePasswordMock).toHaveBeenCalledTimes(1)
    expect(toastMock).toHaveBeenCalledWith({ title: 'auth.passwordChanged' })
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('does not submit twice while the first request is pending', async () => {
    let resolveRequest: () => void = () => {}
    changePasswordMock.mockReturnValue(
      new Promise<void>((resolve) => {
        resolveRequest = resolve
      }),
    )
    const { onOpenChange } = renderDialog()

    fillForm('old-secret', 'new-secret', 'new-secret')
    const submit = screen.getByRole('button', { name: 'common.save' })
    fireEvent.click(submit)
    fireEvent.click(submit)

    expect(changePasswordMock).toHaveBeenCalledTimes(1)

    resolveRequest()
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('clears the form when the dialog closes and reopens', () => {
    function Harness() {
      const [open, setOpen] = useState(true)
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            reopen
          </button>
          <ChangePasswordDialog open={open} onOpenChange={setOpen} />
        </>
      )
    }

    render(<Harness />)
    fillForm('old-secret', 'new-secret', 'new-secret')
    fireEvent.click(screen.getByRole('button', { name: 'common.cancel' }))
    fireEvent.click(screen.getByRole('button', { name: 'reopen' }))

    expect(screen.getByLabelText('auth.currentPassword')).toHaveValue('')
    expect(screen.getByLabelText('auth.newPassword')).toHaveValue('')
    expect(screen.getByLabelText('auth.confirmPassword')).toHaveValue('')
  })

  it('shows a specific error when the current password is wrong and stays open', async () => {
    changePasswordMock.mockRejectedValue({
      response: { status: 400, data: { detail: 'Current password is incorrect' } },
    })
    const { onOpenChange } = renderDialog()

    fillForm('wrong', 'new-secret', 'new-secret')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(await screen.findByText('auth.currentPasswordIncorrect')).toBeInTheDocument()
    expect(screen.getByLabelText('auth.currentPassword')).toHaveValue('wrong')
    expect(screen.getByLabelText('auth.newPassword')).toHaveValue('new-secret')
    expect(screen.getByLabelText('auth.confirmPassword')).toHaveValue('new-secret')
    expect(onOpenChange).not.toHaveBeenCalled()
  })

  it('shows a generic error for other failures and stays open', async () => {
    changePasswordMock.mockRejectedValue(new Error('network'))
    const { onOpenChange } = renderDialog()

    fillForm('old-secret', 'new-secret', 'new-secret')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(await screen.findByText('auth.passwordChangeFailed')).toBeInTheDocument()
    expect(onOpenChange).not.toHaveBeenCalled()
  })
})
