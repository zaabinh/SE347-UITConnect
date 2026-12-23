'use client';

import RegisterForm from '@/features/auth/RegisterForm';
import { useI18n } from '@/shared/i18n';

export default function RegisterPage() {
  const { t } = useI18n();

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4">
      <section className="w-full max-w-md rounded-2xl border border-forum-border bg-forum-surface p-6">
        <h1 className="mb-2 text-2xl font-bold">{t('registerTitle')}</h1>
        <p className="mb-6 text-sm text-slate-600">{t('registerSubtitle')}</p>
        <RegisterForm />
      </section>
    </main>
  );
}
