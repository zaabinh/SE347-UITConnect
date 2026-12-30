'use client';

import { Suspense } from 'react';
import VerifyEmailForm from '@/features/auth/VerifyEmailForm';
import { useI18n } from '@/shared/i18n';

export default function VerifyEmailPage() {
  const { t } = useI18n();
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4">
      <section className="w-full max-w-md rounded-2xl shadow-card bg-forum-surface p-6">
        <Suspense fallback={<p className="text-sm text-slate-700">{t('loading')}</p>}>
          <VerifyEmailForm />
        </Suspense>
      </section>
    </main>
  );
}
