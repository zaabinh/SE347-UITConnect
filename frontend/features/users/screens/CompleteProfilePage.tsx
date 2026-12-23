'use client';

import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import { getErrorDetail, getStoredUser } from '@/shared/api/axios';
import { fetchCurrentUser } from '@/features/auth/api';
import { completeProfile } from '@/features/users/api';
import { getTags } from '@/features/tags/api';
import { uploadImage } from '@/features/media/api';
import { useI18n } from '@/shared/i18n';

const MAJORS = [
  'Computer Science',
  'Software Engineering',
  'Information Systems',
  'Computer Networks',
  'Information Security',
  'Data Science',
  'Other',
];

const CAREER_GOALS_BY_MAJOR: Record<string, string[]> = {
  'Computer Science': ['Backend Engineer', 'AI Engineer', 'ML Engineer', 'Research Engineer', 'Other'],
  'Software Engineering': ['Frontend Engineer', 'Full-stack Engineer', 'Mobile Engineer', 'Backend Engineer', 'Other'],
  'Information Systems': ['Data Engineer', 'Business Analyst', 'Product Engineer', 'Other'],
  'Computer Networks': ['DevOps Engineer', 'Cloud Engineer', 'Site Reliability Engineer', 'Other'],
  'Information Security': ['Security Engineer', 'SOC Analyst', 'Penetration Tester', 'Other'],
  'Data Science': ['Data Scientist', 'ML Engineer', 'Data Analyst', 'Other'],
  Other: ['Other'],
};

export default function CompleteProfilePage() {
  const { t } = useI18n();
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-slate-100">
          <div className="rounded-2xl border border-forum-border bg-forum-surface px-6 py-4 text-sm text-slate-700">{t('profileFormLoading')}</div>
        </main>
      }
    >
      <CompleteProfileContent />
    </Suspense>
  );
}

function CompleteProfileContent() {
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const promptDetails = useMemo(() => searchParams.get('prompt') === 'details', [searchParams]);

  const [tagStatus, setTagStatus] = useState<'unavailable' | 'loading' | 'error' | 'ready'>('loading');
  const [retry, setRetry] = useState(0);
  const [availableTags, setAvailableTags] = useState<string[]>([]);
  const [avatarPreview, setAvatarPreview] = useState('');
  const [form, setForm] = useState({
    username: '',
    fullName: '',
    avatarUrl: '',
    bio: '',
    major: '',
    academicYear: '',
    careerGoal: '',
    interestTags: [] as string[],
    customMajor: '',
    customGoal: '',
  });
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');

  const majorSelection = useMemo(() => {
    if (!form.major) return '';
    return MAJORS.includes(form.major) && form.major !== 'Other' ? form.major : 'Other';
  }, [form.major]);

  const goalOptions = useMemo(() => {
    const key = majorSelection && majorSelection !== 'Other' ? majorSelection : 'Other';
    return CAREER_GOALS_BY_MAJOR[key] || ['Other'];
  }, [majorSelection]);

  const goalSelection = useMemo(() => {
    if (!form.careerGoal) return '';
    return goalOptions.includes(form.careerGoal) && form.careerGoal !== 'Other' ? form.careerGoal : 'Other';
  }, [form.careerGoal, goalOptions]);

  useEffect(() => {
    const user = getStoredUser();
    if (user) {
      setForm((prev) => ({
        ...prev,
        username: user.username || prev.username,
        fullName: user.full_name || '',
        avatarUrl: user.avatar_url || '',
        bio: user.bio || '',
        major: user.major || '',
        academicYear: user.academic_year || '',
        careerGoal: user.career_goal || '',
        interestTags: user.interest_tags || [],
      }));
    }
  }, []);

  useEffect(() => {
    let active = true;
    setTagStatus('loading');
    void (async () => {
      try {
        const user = await fetchCurrentUser();
        if (!active) return;
        if (!user.profile_completed) {
          setTagStatus('unavailable');
          return;
        }
        const tags = await getTags();
        if (active) {
          setAvailableTags(tags.map((tag) => tag.name));
          setTagStatus('ready');
        }
      } catch {
        if (active) setTagStatus('error');
      }
    })();
    return () => { active = false; };
  }, [retry]);

  const selectedTags = useMemo(() => new Set(form.interestTags), [form.interestTags]);

  const toggleTag = useCallback((tag: string) => {
    setForm((prev) => ({
      ...prev,
      interestTags: prev.interestTags.includes(tag)
        ? prev.interestTags.filter((t) => t !== tag)
        : [...prev.interestTags, tag],
    }));
  }, []);

  const onAvatarUpload = async (file?: File) => {
    if (!file) return;
    setUploading(true);
    setError('');
    try {
      const url = await uploadImage(file);
      setForm((prev) => ({ ...prev, avatarUrl: url }));
    } catch (error) {
      setError(getErrorDetail(error, t('profileUploadFailed')));
      return;
    } finally {
      setUploading(false);
    }
    const nextPreview = URL.createObjectURL(file);
    setAvatarPreview((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return nextPreview;
    });
  };

  useEffect(() => {
    return () => {
      if (avatarPreview) URL.revokeObjectURL(avatarPreview);
    };
  }, [avatarPreview]);

  return (
    <main className="min-h-screen bg-gradient-to-br from-slate-100 via-uit-50/50 to-slate-100 px-4 py-8">
      <section className="mx-auto w-full max-w-4xl rounded-3xl border border-forum-border bg-forum-surface/90 p-6 backdrop-blur sm:p-8">
        <div className="mb-6 border-b border-slate-100 pb-5">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            {promptDetails ? t('profileDetailsTitle') : t('profileCompleteTitle')}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {promptDetails
              ? t('profileDetailsDesc')
              : t('profileCompleteDesc')}
          </p>
        </div>

        <form
          className="space-y-6"
          onSubmit={async (event) => {
            event.preventDefault();
            if (uploading) return;
            setLoading(true);
            setError('');
            try {
              await completeProfile({
                username: form.username,
                full_name: form.fullName,
                avatar_url: form.avatarUrl || null,
                bio: form.bio || null,
                major: form.major || null,
                academic_year: form.academicYear || null,
                career_goal: form.careerGoal || null,
                interest_tags: form.interestTags,
              });
              router.push('/feed');
            } catch (submitError: unknown) {
              setError(getErrorDetail(submitError, t('profileCompleteFailed')));
            } finally {
              setLoading(false);
            }
          }}
        >
          <div className="grid gap-6 lg:grid-cols-[280px_minmax(0,1fr)]">
            <aside className="rounded-2xl border border-slate-100 bg-slate-50/70 p-4">
              <p className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-500">{t('profileAvatar')}</p>
              <div className="mt-3 flex items-center gap-3">
                <div className="h-16 w-16 overflow-hidden rounded-2xl border border-forum-border bg-forum-surface">
                  {avatarPreview || form.avatarUrl ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={avatarPreview || form.avatarUrl} alt={t('profileAvatarPreview')} className="h-full w-full object-cover" />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center text-xs text-slate-400">{t('postNoImage')}</div>
                  )}
                </div>
                <label className="rounded-xl border border-forum-border bg-forum-surface px-3 py-2 text-sm font-medium text-slate-700 hover:border-slate-300">
                  <span>{t('profileUpload')}</span>
                  <input type="file" accept="image/jpeg,image/png" disabled={uploading} className="hidden" onChange={(e) => onAvatarUpload(e.target.files?.[0])} />
                </label>
              </div>
              <div className="mt-3">
                <Input
                  id="complete-avatar"
                  label={t('profileAvatarUrl')}
                  value={form.avatarUrl}
                  onChange={(e) => setForm((prev) => ({ ...prev, avatarUrl: e.target.value }))}
                />
              </div>
            </aside>

            <div className="space-y-5">
              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  id="complete-username"
                  label={t('profileUsername')}
                  value={form.username}
                  onChange={(e) => setForm((prev) => ({ ...prev, username: e.target.value }))}
                  required
                />
                <Input
                  id="complete-full-name"
                  label={t('profileFullName')}
                  value={form.fullName}
                  onChange={(e) => setForm((prev) => ({ ...prev, fullName: e.target.value }))}
                  required
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block space-y-2">
                  <span className="text-sm font-medium text-slate-700">{t('profileMajor')}</span>
                  <select
                    value={majorSelection}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        major: e.target.value === 'Other' ? '' : e.target.value,
                      }))
                    }
                    className="w-full rounded-xl border border-slate-300 bg-forum-surface px-3 py-2.5 text-sm"
                  >
                    <option value="">{t('profileSelectMajor')}</option>
                    {MAJORS.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                  {majorSelection === 'Other' ? (
                    <Input
                      id="custom-major"
                      label={t('profileCustomMajor')}
                      value={form.customMajor}
                      onChange={(e) => setForm((p) => ({ ...p, customMajor: e.target.value, major: e.target.value }))}
                    />
                  ) : null}
                </label>

                <label className="block space-y-2">
                  <span className="text-sm font-medium text-slate-700">{t('profileAcademicYear')}</span>
                  <select
                    value={form.academicYear}
                    onChange={(e) => setForm((p) => ({ ...p, academicYear: e.target.value }))}
                    className="w-full rounded-xl border border-slate-300 bg-forum-surface px-3 py-2.5 text-sm"
                  >
                    <option value="">{t('profileSelectYear')}</option>
                    {[1, 2, 3, 4, 5, 6].map((y) => (
                      <option key={y} value={`Year ${y}`}>
                        {t('profileYear')} {y}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block space-y-2">
                <span className="text-sm font-medium text-slate-700">{t('profileCareerGoal')}</span>
                <select
                  value={goalSelection}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      careerGoal: e.target.value === 'Other' ? '' : e.target.value,
                    }))
                  }
                  className="w-full rounded-xl border border-slate-300 bg-forum-surface px-3 py-2.5 text-sm"
                >
                  <option value="">{t('profileSelectCareerGoal')}</option>
                  {goalOptions.map((g) => (
                    <option key={g} value={g}>
                      {g}
                    </option>
                  ))}
                </select>
                {goalSelection === 'Other' ? (
                  <Input
                    id="custom-goal"
                    label={t('profileCustomCareerGoal')}
                    value={form.customGoal}
                    onChange={(e) => setForm((p) => ({ ...p, customGoal: e.target.value, careerGoal: e.target.value }))}
                  />
                ) : null}
              </label>

              <div className="rounded-2xl border border-slate-100 bg-slate-50/70 p-4">
                <p className="text-sm font-semibold text-slate-800">{t('profileInterestTags')}</p>
                {tagStatus === 'unavailable' && <p>{t('profileTagsLater')}</p>}
                {tagStatus === 'loading' && <output>{t('tagsLoading')}</output>}
                {tagStatus === 'error' && (
                  <p role="alert">{t('tagsError')} <button type="button" className="underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button></p>
                )}
                {tagStatus === 'ready' && !availableTags.length && <p>{t('tagsEmpty')}</p>}
                <div className="mt-3 flex flex-wrap gap-2">
                  {availableTags.map((tag) => {
                    const active = selectedTags.has(tag);
                    return (
                      <button
                        key={tag}
                        type="button"
                        onClick={() => toggleTag(tag)}
                        className={`rounded-full border px-3 py-1 text-sm transition ${
                          active ? 'border-forum-primary bg-forum-primary/10 text-forum-primary' : 'border-slate-300 bg-forum-surface text-slate-700'
                        }`}
                      >
                        #{tag}
                      </button>
                    );
                  })}
                </div>
              </div>

              <label className="block space-y-2">
                <span className="text-sm font-medium text-slate-700">{t('profileBio')}</span>
                <textarea
                  value={form.bio}
                  onChange={(e) => setForm((prev) => ({ ...prev, bio: e.target.value }))}
                  className="min-h-28 w-full rounded-xl border border-slate-300 bg-forum-surface px-3 py-2.5 text-sm"
                  placeholder={t('profileBioPlaceholder')}
                />
              </label>
            </div>
          </div>

          {error ? <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-600">{error}</p> : null}

          <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-5">
            {promptDetails && tagStatus !== 'unavailable' ? (
              <Button
                type="button"
                variant="outline"
                onClick={async () => {
                  try {
                    const user = await fetchCurrentUser();
                    if (!user.profile_completed) {
                      setTagStatus('unavailable');
                      return;
                    }
                    localStorage.setItem(`profile_details_skipped:${user.id || user.email}`, '1');
                    router.push('/feed');
                  } catch {
                    setError(t('profileCheckFailed'));
                  }
                }}
              >
                {t('profileSkip')}
              </Button>
            ) : null}
            <Button type="submit" disabled={loading || uploading}>
              {loading ? t('saving') : t('profileCompleteTitle')}
            </Button>
          </div>
        </form>
      </section>
    </main>
  );
}
