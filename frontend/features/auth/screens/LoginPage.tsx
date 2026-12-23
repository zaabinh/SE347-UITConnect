'use client';

import { Suspense } from 'react';
import LoginForm from '@/features/auth/LoginForm';
import { useI18n } from '@/shared/i18n';

function LoginPageContent() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-100 via-uit-50 to-slate-100 px-4 py-10">
      <section className="w-full max-w-md rounded-3xl border border-forum-border bg-forum-surface/90 p-6 backdrop-blur">
        <LoginForm />
      </section>
    </main>
  );
}

export default function LoginPage() {
  const { t } = useI18n();
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-slate-100">
          <div className="rounded-2xl border border-forum-border bg-forum-surface px-6 py-4 text-sm text-slate-700">{t('loading')}</div>
        </main>
      }
    >
      <LoginPageContent />
    </Suspense>
  );
}
