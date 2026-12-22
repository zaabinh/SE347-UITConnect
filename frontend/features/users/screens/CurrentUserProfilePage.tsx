'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { CurrentProfile, getMyProfile } from '@/features/users/api';

import LoadError from '@/shared/ui/LoadError';
import { useI18n } from '@/shared/i18n';

export default function CurrentUserProfilePage() {
  const { t } = useI18n();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [profile, setProfile] = useState<CurrentProfile | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const data = await getMyProfile();
        if (data.username && new URLSearchParams(window.location.search).get('tab') === 'bookmarks') {
          window.location.replace('/profile/' + encodeURIComponent(data.username) + '?tab=bookmarks');
          return;
        }
        setProfile(data);
      } catch {
        setError('failed');
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  if (loading) return <main className="flex min-h-screen items-center justify-center">{t('loading')}</main>;
  if (error) return <LoadError message={t('profileLoadFailed')} />;
  if (!profile) return null;

  return (
    <main className="mx-auto max-w-3xl p-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-card">
        <h1 className="text-2xl font-bold">{profile.full_name}</h1>
        <p className="mt-1 text-slate-600">@{profile.username}</p>
        <p className="mt-4 text-slate-700">{profile.bio || t('profileNoBioShort')}</p>
        <div className="mt-6 grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 p-3">
            <p className="text-xs uppercase tracking-wide text-slate-500">{t('profileMajor')}</p>
            <p className="mt-1 font-semibold text-slate-900">{profile.major || t('profileNotSet')}</p>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <p className="text-xs uppercase tracking-wide text-slate-500">{t('profileAcademicYear')}</p>
            <p className="mt-1 font-semibold text-slate-900">{profile.academic_year || t('profileNotSet')}</p>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <p className="text-xs uppercase tracking-wide text-slate-500">{t('profileCareerGoal')}</p>
            <p className="mt-1 font-semibold text-slate-900">{profile.career_goal || t('profileNotSet')}</p>
          </div>
        </div>
        <div className="mt-4">
          <p className="text-xs uppercase tracking-wide text-slate-500">{t('profileInterestTags')}</p>
          <p className="mt-1 text-slate-800">
            {profile.interest_tags?.length ? profile.interest_tags.join(', ') : t('profileNotSet')}
          </p>
        </div>
        <Link href="/profile/edit" className="mt-6 inline-flex rounded-xl bg-forum-primary px-4 py-2 text-sm font-semibold text-white">
          {t('profileEdit')}
        </Link>
      </div>
    </main>
  );
}
