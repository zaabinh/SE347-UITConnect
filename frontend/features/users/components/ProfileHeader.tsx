'use client';

import Link from 'next/link';
import { FiBookOpen, FiEdit3 } from 'react-icons/fi';
import Avatar from '@/shared/ui/Avatar';
import FollowButton from '@/features/users/FollowButton';
import { ProfileSummary } from '@/features/users/api';
import { useI18n } from '@/shared/i18n';

type ProfileHeaderProps = {
  user: ProfileSummary;
  isCurrentUser: boolean;
  isFollowing: boolean;
  onToggleFollow: (nextFollowing: boolean) => void;
};

const stats = [
  { key: 'posts_count', label: 'profilePosts' },
  { key: 'followers_count', label: 'profileFollowers' },
  { key: 'following_count', label: 'profileFollowing' },
] as const;

export default function ProfileHeader({ user, isCurrentUser, isFollowing, onToggleFollow }: ProfileHeaderProps) {
  const { t } = useI18n();
  return (
    <section className="dashboard-card overflow-hidden">
      <div className="relative h-44 bg-[radial-gradient(circle_at_top_left,rgba(72,200,255,0.55),transparent_28%),linear-gradient(135deg,#1c44b4_0%,#376bb4_48%,#88a8ff_100%)]">
        <div className="absolute inset-0 bg-[linear-gradient(120deg,rgba(255,255,255,0.10)_0%,rgba(255,255,255,0)_45%)]" />
        <div className="absolute left-6 top-6 rounded-full border border-white/20 bg-white/15 px-3 py-1 text-xs font-semibold uppercase tracking-[0.28em] text-white/90 backdrop-blur-md">
          {t('profileLabel')}
        </div>
      </div>

      <div className="relative px-6 pb-6">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
            <div className="-mt-12 rounded-full border-[6px] border-forum-border">
              <Avatar src={user.avatar_url} alt={user.full_name} size={104} />
            </div>
            <div className="pb-1">
              <div className="flex flex-wrap items-center gap-3">
                <h1 className="text-3xl font-semibold tracking-tight text-ink-900">{user.full_name}</h1>
                <span className="rounded-full bg-gradient-to-r from-uit-50 to-ai-cyan/20 px-3 py-1 text-xs font-semibold text-uit-700">
                  @{user.username}
                </span>
              </div>
              <p className="mt-3 max-w-2xl text-sm leading-7 text-ink-600">{user.bio || t('profileNoBioShort')}</p>

              <div className="mt-4 grid gap-2 sm:grid-cols-3">
                <div className="rounded-xl border border-forum-border bg-forum-surface/80 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-[0.2em] text-slate-500">{t('profileMajor')}</p>
                  <p className="mt-1 text-sm font-semibold text-slate-900">{user.major || t('profileNotSet')}</p>
                </div>
                <div className="rounded-xl border border-forum-border bg-forum-surface/80 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-[0.2em] text-slate-500">{t('profileAcademicYear')}</p>
                  <p className="mt-1 text-sm font-semibold text-slate-900">{user.academic_year || t('profileNotSet')}</p>
                </div>
                <div className="rounded-xl border border-forum-border bg-forum-surface/80 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-[0.2em] text-slate-500">{t('profileCareerGoal')}</p>
                  <p className="mt-1 text-sm font-semibold text-slate-900">{user.career_goal || t('profileNotSet')}</p>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-[0.18em] text-slate-500">
                  <FiBookOpen className="h-3.5 w-3.5" />
                  {t('profileInterests')}
                </span>
                {user.interest_tags?.length ? (
                  user.interest_tags.map((tag) => (
                    <span key={tag} className="rounded-full border border-forum-border bg-forum-surface px-2.5 py-1 text-xs font-medium text-uit-700">
                      #{tag}
                    </span>
                  ))
                ) : (
                  <span className="text-xs text-slate-400">{t('profileNotSet')}</span>
                )}
              </div>
            </div>
          </div>

          {isCurrentUser ? (
            <Link href="/profile/edit" className="inline-flex items-center gap-2 rounded-2xl bg-uit-600 px-4 py-2.5 text-sm font-semibold text-white">
              <FiEdit3 className="h-4 w-4" />
              {t('profileEdit')}
            </Link>
          ) : user.id ? (
            <FollowButton userId={user.id} isFollowing={isFollowing} onToggle={onToggleFollow} />
          ) : null}
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-3">
          {stats.map((stat) => (
            <div key={stat.key} className="rounded-[24px] border border-forum-border bg-forum-surface/80 p-5">
              <p className="text-xs uppercase tracking-[0.28em] text-ink-400">{t(stat.label)}</p>
              <p className="mt-3 text-3xl font-semibold tracking-tight text-ink-900">{user[stat.key].toLocaleString()}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
