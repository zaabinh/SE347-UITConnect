'use client';

import { useState } from 'react';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import { requestPasswordReset } from '@/features/auth/api';
import { useI18n } from '@/shared/i18n';

export default function ForgotPasswordPage() {
  const { t } = useI18n();
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4">
      <section className="w-full max-w-md rounded-2xl border border-forum-border bg-forum-surface p-6">
        <h1 className="mb-2 text-2xl font-bold">{t('forgotTitle')}</h1>
        <p className="mb-6 text-sm text-slate-600">{t('forgotSubtitle')}</p>
        <form
          className="space-y-4"
          onSubmit={async (event) => {
            event.preventDefault();
            setLoading(true);
            setMessage('');
            setError('');
            try {
              const response = await requestPasswordReset(email);
              setMessage(response.data.message ?? t('forgotReceived'));
            } catch {
              setError(t('forgotFailed'));
            } finally {
              setLoading(false);
            }
          }}
        >
          <Input id="forgot-email" label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          {error ? <p role="alert" className="text-rose-600">{error}</p> : null}
          {message ? <p className="rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{message}</p> : null}
          <Button type="submit" className="w-full" disabled={loading}>
            {loading ? t('forgotSending') : t('forgotSubmit')}
          </Button>
        </form>
      </section>
    </main>
  );
}
