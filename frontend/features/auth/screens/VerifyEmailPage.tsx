'use client';

import Link from 'next/link';
import { useI18n } from '@/shared/i18n';

export default function VerifyEmailPage() {
  const { t } = useI18n();
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4">
      <section className="card-surface max-w-md p-6">
        <h1 className="text-xl font-semibold">{t('verificationDisabled')}</h1>
        <Link href="/login" className="mt-4 inline-block text-uit-700">{t('registerLogin')}</Link>
      </section>
    </main>
  );
}
