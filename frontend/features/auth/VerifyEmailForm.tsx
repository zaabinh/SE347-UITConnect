'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import { resendVerification, verifyEmail } from '@/features/auth/api';
import { useI18n } from '@/shared/i18n';

type Status = 'waiting' | 'verifying' | 'verified' | 'invalid' | 'failed';

/**
 * Two ways in: the emailed link (?token=) confirms the address at once, and the page after
 * registration (?email=) says to check the inbox. Both can request a new link.
 */
export default function VerifyEmailForm() {
  const { t } = useI18n();
  const searchParams = useSearchParams();
  const token = searchParams.get('token') || '';
  const [status, setStatus] = useState<Status>(token ? 'verifying' : 'waiting');
  const [email, setEmail] = useState(searchParams.get('email') || '');
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const started = useRef(false);

  const verify = useCallback(async () => {
    setStatus('verifying');
    try {
      await verifyEmail(token);
      setStatus('verified');
    } catch (verifyError: any) {
      // Only 400 and 422 mean that the link itself is bad. Anything else may work on a retry.
      setStatus([400, 422].includes(verifyError?.response?.status) ? 'invalid' : 'failed');
    }
  }, [token]);

  useEffect(() => {
    // React runs effects twice in development, and a token works only once.
    if (!token || started.current) return;
    started.current = true;
    void verify();
  }, [token, verify]);

  const onResend = async (event: FormEvent) => {
    event.preventDefault();
    setSending(true);
    setNotice('');
    setError('');
    try {
      await resendVerification(email.trim());
      setNotice(t('verifyResent'));
    } catch (resendError: any) {
      setError(t(resendError?.response?.status === 429 ? 'verifyTooMany' : 'verifyResendFailed'));
    } finally {
      setSending(false);
    }
  };

  const messages = {
    waiting: t('verifyWaiting'),
    verifying: t('verifyChecking'),
    verified: t('verifyDone'),
    invalid: t('verifyInvalid'),
    failed: t('verifyFailed'),
  };

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">{t('verifyTitle')}</h1>
      <p role="status" className="text-sm text-slate-600">{messages[status]}</p>
      {status === 'failed' ? (
        <Button type="button" className="w-full" onClick={() => void verify()}>{t('retry')}</Button>
      ) : null}
      {status === 'waiting' || status === 'invalid' ? (
        <form className="space-y-4" onSubmit={onResend}>
          <Input id="verify-email" label={t('registerEmail')} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          {error ? <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-600">{error}</p> : null}
          {notice ? <p role="status" className="rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{notice}</p> : null}
          <Button type="submit" variant="outline" className="w-full" disabled={sending}>
            {sending ? t('forgotSending') : t('verifyResend')}
          </Button>
        </form>
      ) : null}
      <Link href="/login" className="inline-block text-sm font-semibold text-forum-primary">{t('registerLogin')}</Link>
    </div>
  );
}
