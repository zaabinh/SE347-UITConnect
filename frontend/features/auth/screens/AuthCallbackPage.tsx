'use client';

import { Suspense, useEffect, useRef } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { clearAuthSession, saveAuthSession } from '@/shared/api/axios';
import { exchangeGoogleCallback, fetchCurrentUser } from '@/features/auth/api';
import { getLocalRedirectPath } from '@/features/auth/authRedirect';
import { useI18n } from '@/shared/i18n';

function AuthCallbackContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const code = searchParams.get('code');
    if (!code) {
      router.replace('/login');
      return;
    }

    void exchangeGoogleCallback(code)
      .then(async (response) => {
        saveAuthSession(response);
        await fetchCurrentUser();
        router.replace(getLocalRedirectPath(response.next_path));
      })
      .catch(() => {
        clearAuthSession();
        router.replace('/login');
      });
  }, [router, searchParams]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100">
      <div className="rounded-2xl shadow-card bg-forum-surface px-6 py-4 text-sm text-slate-700">
        Completing sign-in...
      </div>
    </main>
  );
}

export default function AuthCallbackPage() {
  const { t } = useI18n();
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-slate-100">
          <div className="rounded-2xl shadow-card bg-forum-surface px-6 py-4 text-sm text-slate-700">{t('loading')}</div>
        </main>
      }
    >
      <AuthCallbackContent />
    </Suspense>
  );
}
