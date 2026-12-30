'use client';

import axios, { AxiosError, InternalAxiosRequestConfig } from 'axios';

function resolveApiBaseUrl() {
  const value = process.env.NEXT_PUBLIC_API_URL?.trim();

  if (!value) {
    return undefined;
  }

  try {
    return `${new URL(value).origin}/api/v1`;
  } catch {
    return undefined;
  }
}

export const API_BASE_URL = resolveApiBaseUrl();
const ACCESS_TOKEN_KEY = 'access_token';
const REFRESH_TOKEN_KEY = 'refresh_token';
const USER_KEY = 'auth_user';

export type TokenResponse = {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
};

export type ProblemDetails = {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance: string;
  code: string;
  request_id: string;
  errors?: Array<{ loc: Array<string | number>; msg: string; type: string }> | null;
};

export function getErrorDetail(error: unknown, fallback: string) {
  if (axios.isAxiosError<ProblemDetails>(error) && typeof error.response?.data?.detail === 'string') {
    return error.response.data.detail;
  }
  return error instanceof Error ? error.message : fallback;
}

export type AuthUser = {
  id: string;
  username: string | null;
  email: string;
  full_name: string;
  avatar_url?: string | null;
  bio?: string | null;
  major?: string | null;
  academic_year?: string | null;
  career_goal?: string | null;
  interest_tags?: string[];
  role: string;
  status: string;
  provider: string;
  is_verified: boolean;
  profile_completed: boolean;
};

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

type RetryableRequestConfig = InternalAxiosRequestConfig & {
  _retry?: boolean;
};

const authListeners = new Set<() => void>();

/** Runs after this tab saves or clears its session; other tabs get a storage event. */
export function onAuthChange(listener: () => void) {
  authListeners.add(listener);
}

let refreshPromise: Promise<string | null> | null = null;

function isAnonymousAuthRequest(url?: string) {
  return /^\/auth\/(login|register|refresh|logout|forgot-password|reset-password|verify-email|resend-verification|google\/login|google\/callback|google\/exchange)(?:\?|$)/.test(url ?? '');
}

export function getAccessToken() {
  if (typeof window === 'undefined') {
    return null;
  }
  return localStorage.getItem(ACCESS_TOKEN_KEY);
}

export function getRefreshToken() {
  if (typeof window === 'undefined') {
    return null;
  }
  return localStorage.getItem(REFRESH_TOKEN_KEY);
}

export function getStoredUser(): AuthUser | null {
  if (typeof window === 'undefined') {
    return null;
  }

  const rawUser = localStorage.getItem(USER_KEY);
  if (!rawUser) {
    return null;
  }

  try {
    return JSON.parse(rawUser) as AuthUser;
  } catch {
    localStorage.removeItem(USER_KEY);
    return null;
  }
}

export function saveAuthSession(tokens: TokenResponse, user?: AuthUser | null) {
  if (typeof window === 'undefined') {
    return;
  }

  localStorage.setItem(ACCESS_TOKEN_KEY, tokens.access_token);
  localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);

  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  }
  authListeners.forEach((listener) => listener());
}

export function saveStoredUser(user: AuthUser | null) {
  if (typeof window === 'undefined') {
    return;
  }

  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
    return;
  }

  localStorage.removeItem(USER_KEY);
}

export function clearAuthSession() {
  if (typeof window === 'undefined') {
    return;
  }

  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  authListeners.forEach((listener) => listener());
}

/** Exchange the refresh token, which works only once, and store the new pair. */
async function rotateTokens(refreshToken: string) {
  // While this tab waited for its turn, another one may have rotated the token or signed out.
  if (getRefreshToken() !== refreshToken) {
    return getAccessToken();
  }

  const response = await api.post<TokenResponse>(
    '/auth/refresh',
    { refresh_token: refreshToken },
    { headers: { Authorization: undefined } }
  );
  saveAuthSession(response.data, getStoredUser());
  return response.data.access_token;
}

export async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    clearAuthSession();
    return null;
  }

  if (!refreshPromise) {
    // Tabs share one refresh token, so a browser-wide lock lets them refresh one after another.
    // Browsers offer locks only on HTTPS and localhost.
    const locks = typeof navigator === 'undefined' ? undefined : navigator.locks;
    const rotate = () => rotateTokens(refreshToken);
    refreshPromise = (locks ? locks.request('uitconnect-auth-refresh', rotate) : rotate())
      .catch((error) => {
        const status = axios.isAxiosError(error) ? error.response?.status : undefined;
        if (!status || status >= 500 || status === 429) throw error;
        clearAuthSession();
        return null;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }

  return refreshPromise;
}

api.interceptors.request.use((config) => {
  if (!API_BASE_URL) {
    throw new Error('Missing or invalid NEXT_PUBLIC_API_URL. Set it to your deployed backend origin, for example https://api.example.com.');
  }

  const token = getAccessToken();
  config.headers = config.headers ?? {};
  if (isAnonymousAuthRequest(config.url)) {
    config.headers.delete('Authorization');
  } else if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const axiosError = error as AxiosError;
    const originalRequest = axiosError.config as RetryableRequestConfig | undefined;
    if (!originalRequest) {
      return Promise.reject(error);
    }

    const isUnauthorized = axiosError.response?.status === 401;
    const isAnonymousRequest = isAnonymousAuthRequest(originalRequest.url);

    if (isUnauthorized && !originalRequest._retry && !isAnonymousRequest) {
      originalRequest._retry = true;
      const newAccessToken = await refreshAccessToken();

      if (newAccessToken) {
        originalRequest.headers = originalRequest.headers ?? {};
        originalRequest.headers.Authorization = `Bearer ${newAccessToken}`;
        return api(originalRequest);
      }
    }

    return Promise.reject(error);
  }
);
