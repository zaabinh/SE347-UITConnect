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

export function verifyEmail(token: string) {
  return api.post('/auth/verify-email', { token });
}

export function resendVerification(email: string) {
  return api.post('/auth/resend-verification', { email });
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

let signedInUser: AuthUser | null = null;

/** Hand the user loaded at sign-in to the next page, so its guard does not request it again. */
export function handOffSignedInUser(user: AuthUser) {
  signedInUser = user;
}

/** Works once; later pages check the session with the API as usual. */
export function takeSignedInUser() {
  const user = signedInUser;
  signedInUser = null;
  return user;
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
