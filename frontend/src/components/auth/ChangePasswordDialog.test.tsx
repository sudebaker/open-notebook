import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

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

  it('changes the password, toasts and closes', async () => {
    changePasswordMock.mockResolvedValue(undefined)
    const { onOpenChange } = renderDialog()

    fillForm('old-secret', 'new-secret', 'new-secret')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(changePasswordMock).toHaveBeenCalledWith({
        current_password: 'old-secret',
        new_password: 'new-secret',
      }),
    )
    expect(toastMock).toHaveBeenCalledWith({ title: 'auth.passwordChanged' })
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('shows a specific error when the current password is wrong and stays open', async () => {
    changePasswordMock.mockRejectedValue({
      response: { status: 400, data: { detail: 'Current password is incorrect' } },
    })
    const { onOpenChange } = renderDialog()

    fillForm('wrong', 'new-secret', 'new-secret')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(await screen.findByText('auth.currentPasswordIncorrect')).toBeInTheDocument()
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
