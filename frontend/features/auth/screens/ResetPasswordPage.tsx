'use client';

import { Suspense, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import { resetPassword } from '@/features/auth/api';
import { useI18n } from '@/shared/i18n';

function ResetPasswordContent() {
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const token = searchParams.get('token') || '';
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const onSubmit = async () => {
    if (!token) {
      setError(t('resetMissingToken'));
      return;
    }
    if (!password || password.length < 6) {
      setError(t('resetTooShort'));
      return;
    }
    if (password !== confirmPassword) {
      setError(t('resetMismatch'));
      return;
    }
    setLoading(true);
    setError('');
    setMessage('');
    try {
      await resetPassword(token, password);
      setMessage(t('resetSuccess'));
      setTimeout(() => router.push('/login'), 1200);
    } catch (err: any) {
      setError(err?.response?.data?.detail || t('resetFailed'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4">
      <section className="w-full max-w-md rounded-2xl border border-forum-border bg-forum-surface p-6">
        <h1 className="mb-2 text-2xl font-bold">{t('resetTitle')}</h1>
        <p className="mb-6 text-sm text-slate-600">{t('resetSubtitle')}</p>
        <div className="space-y-4">
          <Input id="new-password" label={t('resetNewPassword')} type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <Input id="confirm-password" label={t('resetConfirmPassword')} type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} />
          <Button type="button" className="w-full" disabled={loading} onClick={onSubmit}>
            {loading ? t('resetSubmitting') : t('resetTitle')}
          </Button>
        </div>
        {message ? <p className="mt-4 rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{message}</p> : null}
        {error ? <p className="mt-4 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-600">{error}</p> : null}
      </section>
    </main>
  );
}

export default function ResetPasswordPage() {
  const { t } = useI18n();
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-slate-100">
          <div className="rounded-2xl border border-forum-border bg-forum-surface px-6 py-4 text-sm text-slate-700">{t('loading')}</div>
        </main>
      }
    >
      <ResetPasswordContent />
    </Suspense>
  );
}
