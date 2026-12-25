'use client';

import { api, clearAuthSession, getRefreshToken, saveStoredUser } from '@/shared/api/axios';
import type { AuthUser, TokenResponse } from '@/shared/api/axios';

export type OAuthExchangeResponse = TokenResponse & {
  next_path: string;
};

export async function exchangeGoogleCallback(code: string) {
  const response = await api.post<OAuthExchangeResponse>('/auth/google/exchange', { code });
  return response.data;
}
export function login(identifier: string, password: string) {
  return api.post<TokenResponse>('/auth/login', { identifier, password });
}

export function register(payload: { username: string; email: string; full_name: string; password: string }) {
  return api.post<{ message?: string }>('/auth/register', payload);
}

export function requestPasswordReset(email: string) {
  return api.post<{ message?: string }>('/auth/forgot-password', { email });
}

export function resetPassword(token: string, password: string) {
  return api.post('/auth/reset-password', { token, password });
}

export async function fetchCurrentUser() {
  const response = await api.get<AuthUser>('/auth/me');
  saveStoredUser(response.data);
  return response.data;
}

export async function logout() {
  const refreshToken = getRefreshToken();
  if (refreshToken) {
    try {
      await api.post('/auth/logout', { refresh_token: refreshToken });
    } catch {
      // The client must still remove local tokens if the server session is already gone.
    }
  }

  clearAuthSession();
}
