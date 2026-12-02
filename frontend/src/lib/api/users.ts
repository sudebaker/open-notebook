import apiClient from './client'

export type UserRole = 'admin' | 'member'
export type UserStatus = 'active' | 'disabled'

/**
 * Public account representation returned by the administrator endpoints.
 * Password hashes are never part of this shape.
 */
export interface User {
  id: string
  username: string
  role: UserRole
  status: UserStatus
  created: string | null
}

export interface CreateUserPayload {
  username: string
  password: string
  role: UserRole
}

export interface UpdateUserPayload {
  role?: UserRole
  status?: UserStatus
}

export async function listUsers(): Promise<User[]> {
  const response = await apiClient.get<User[]>('/users')
  return response.data
}

export async function createUser(payload: CreateUserPayload): Promise<User> {
  const response = await apiClient.post<User>('/users', payload)
  return response.data
}

export async function updateUser(
  userId: string,
  payload: UpdateUserPayload,
): Promise<User> {
  const response = await apiClient.patch<User>(`/users/${userId}`, payload)
  return response.data
}

export async function deleteUser(userId: string): Promise<void> {
  await apiClient.delete(`/users/${userId}`)
}

export async function resetUserPassword(
  userId: string,
  newPassword: string,
): Promise<void> {
  await apiClient.post(`/users/${userId}/reset-password`, {
    new_password: newPassword,
  })
}

export async function revokeUserSessions(userId: string): Promise<void> {
  await apiClient.post(`/users/${userId}/revoke-sessions`)
}
