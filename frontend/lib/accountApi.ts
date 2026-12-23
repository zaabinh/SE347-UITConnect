'use client';

import { api } from '@/lib/axios';

export type AuthSession = {
  id: string;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  expires_at: string;
  is_current: boolean;
};

export type AccountPreferences = {
  email_notifications: boolean;
  post_notifications: boolean;
  recommendation_notifications: boolean;
};

export async function changePassword(currentPassword: string, newPassword: string) {
  const response = await api.post<{ message: string }>('/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  });
  return response.data;
}

export async function getAuthSessions() {
  const response = await api.get<AuthSession[]>('/auth/sessions');
  return response.data;
}

export async function revokeAuthSession(sessionId: string) {
  const response = await api.delete<{ message: string }>(`/auth/sessions/${sessionId}`);
  return response.data;
}

export async function getAccountPreferences() {
  const response = await api.get<AccountPreferences>('/auth/preferences');
  return response.data;
}

export async function updateAccountPreferences(preferences: AccountPreferences) {
  const response = await api.put<AccountPreferences>('/auth/preferences', preferences);
  return response.data;
}
