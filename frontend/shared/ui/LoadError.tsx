'use client';

import { useI18n } from '@/shared/i18n';

export default function LoadError({ message }: Readonly<{ message?: string }>) {
  const { t } = useI18n();
  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <div role="alert" className="card-surface p-6">
        <p>{message ?? t('sessionError')}</p>
        <button type="button" className="mt-3 font-semibold text-uit-700 underline" onClick={() => window.location.reload()}>
          {t('retry')}
        </button>
      </div>
    </main>
  );
}
