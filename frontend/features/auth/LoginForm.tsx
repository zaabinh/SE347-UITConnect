'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { FormEvent, useEffect, useMemo, useState } from 'react';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import { fetchCurrentUser, handOffSignedInUser, login } from '@/features/auth/api';
import { API_BASE_URL, saveAuthSession, saveStoredUser } from '@/shared/api/axios';
import { useI18n } from '@/shared/i18n';

// Public demo account, inlined at build time; the button is hidden when either value is unset.
const DEMO_EMAIL = process.env.NEXT_PUBLIC_DEMO_EMAIL?.trim() || '';
const DEMO_PASSWORD = process.env.NEXT_PUBLIC_DEMO_PASSWORD || '';

export default function LoginForm() {
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [error, setError] = useState('');
  const [needsVerification, setNeedsVerification] = useState(false);

  const bannedMessage = useMemo(
    () => (searchParams.get('status') === 'banned' ? t('loginBanned') : ''),
    [searchParams, t]
  );

  // Use the time spent typing: load the feed page and wake the API, which sleeps when idle.
  useEffect(() => {
    router.prefetch('/feed');
    if (API_BASE_URL) {
      fetch(new URL('/health', API_BASE_URL), { mode: 'no-cors', credentials: 'omit' }).catch(() => {});
    }
  }, [router]);

  const signIn = async (loginIdentifier: string, loginPassword: string) => {
    setError('');
    setNeedsVerification(false);
    setLoading(true);
    try {
      const tokenResponse = await login(loginIdentifier, loginPassword);
      saveAuthSession(tokenResponse.data);
      const currentUser = await fetchCurrentUser();
      saveStoredUser(currentUser);
      // Keep the button busy until the next route renders; this form unmounts on navigation.
      setRedirecting(true);
      const skipKey = `profile_details_skipped:${currentUser.id || currentUser.email}`;
      const hasExtendedProfile = Boolean(
        (currentUser.major && currentUser.major.trim()) ||
          (currentUser.academic_year && currentUser.academic_year.trim()) ||
          (currentUser.career_goal && currentUser.career_goal.trim())
      );
      if (!currentUser.profile_completed) {
        router.replace('/complete-profile');
        return;
      }
      if (!hasExtendedProfile && typeof window !== 'undefined' && localStorage.getItem(skipKey) !== '1') {
        router.replace('/complete-profile?prompt=details');
        return;
      }
      handOffSignedInUser(currentUser);
      router.replace('/feed');
    } catch (submitError: any) {
      setError(submitError?.response?.data?.detail || t('loginFailed'));
      setNeedsVerification(submitError?.response?.data?.code === 'EMAIL_NOT_VERIFIED');
      setLoading(false);
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void signIn(identifier.trim(), password);
  };

  return (
    <form className="space-y-3" onSubmit={onSubmit}>
      <h1 className="text-2xl font-bold text-slate-900">{t('loginTitle')}</h1>
      <Input
        id="login-identifier"
        label={t('loginIdentifier')}
        value={identifier}
        onChange={(e) => setIdentifier(e.target.value)}
        required
      />
      <Input
        id="login-password"
        label={t('loginPassword')}
        type={showPassword ? 'text' : 'password'}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        required
      />
      <button
        type="button"
        onClick={() => setShowPassword((prev) => !prev)}
        className="text-sm font-medium text-forum-primary"
      >
        {showPassword ? t('loginHidePassword') : t('loginShowPassword')}
      </button>
      <Button type="submit" className="w-full" disabled={loading}>
        {loading ? (
          <span className="inline-flex items-center gap-2" aria-live="polite">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            {redirecting ? t('loginRedirecting') : t('loginSubmitting')}
          </span>
        ) : (
          t('loginSubmit')
        )}
      </Button>
      {bannedMessage ? <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{bannedMessage}</p> : null}
      {error ? <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p> : null}
      {needsVerification ? (
        <Link
          href={`/verify-email${identifier.includes('@') ? `?email=${encodeURIComponent(identifier.trim())}` : ''}`}
          className="block text-sm font-semibold text-forum-primary"
        >
          {t('verifyTitle')}
        </Link>
      ) : null}
      <p className="text-sm text-slate-600">
        {t('loginForgot')}{' '}
        <Link href="/forgot-password" className="font-semibold text-forum-primary">
          {t('loginReset')}
        </Link>
      </p>
      <p className="text-sm text-slate-600">
        {t('loginNoAccount')}{' '}
        <Link href="/register" className="font-semibold text-forum-primary">
          {t('loginRegister')}
        </Link>
      </p>
      {DEMO_EMAIL && DEMO_PASSWORD ? (
        <Button type="button" variant="outline" className="w-full" disabled={loading} onClick={() => void signIn(DEMO_EMAIL, DEMO_PASSWORD)}>
          {t('loginDemo')}
        </Button>
      ) : null}
    </form>
  );
}
