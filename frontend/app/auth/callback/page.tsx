'use client';

export const dynamic = 'force-dynamic';

import { Suspense, useEffect, useRef } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  api,
  clearAuthSession,
  fetchCurrentUser,
  saveAuthSession,
} from '@/lib/axios';
import type { TokenResponse } from '@/lib/axios';

type OAuthExchangeResponse = TokenResponse & {
  next_path: string;
};

function AuthCallbackContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) {
      return;
    }
    started.current = true;

    const code = searchParams.get('code');
    if (!code) {
      router.replace('/login');
      return;
    }

    void api.post<OAuthExchangeResponse>('/auth/google/exchange', { code })
      .then(async (response) => {
        saveAuthSession(response.data);
        await fetchCurrentUser();
        router.replace(response.data.next_path);
      })
      .catch(() => {
        clearAuthSession();
        router.replace('/login');
      });
  }, [router, searchParams]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100">
      <div className="rounded-2xl bg-white px-6 py-4 text-sm text-slate-700 shadow-card">
        Completing sign-in...
      </div>
    </main>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-slate-100">
          <div className="rounded-2xl bg-white px-6 py-4 text-sm text-slate-700 shadow-card">Loading...</div>
        </main>
      }
    >
      <AuthCallbackContent />
    </Suspense>
  );
}
