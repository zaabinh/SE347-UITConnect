'use client';

import Link from 'next/link';
import CoverImage from '@/features/media/CoverImage';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import ProfileHeader from '@/features/users/components/ProfileHeader';
import ProfileTabs, { ProfileTab } from '@/features/users/components/ProfileTabs';
import { useToast } from '@/shared/ui/Toast';
import LoadError from '@/shared/ui/LoadError';
import { useI18n } from '@/shared/i18n';
import { getMyProfile, getUserBookmarks, getUserComments, getUserPosts, getUserProfile, ProfileComment, ProfilePost, ProfileSummary } from '@/features/users/api';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';

// Marker for the generic load error; translated at render so switching language needs no refetch.
const LOAD_FAILED = 'load-failed';

function formatDate(value: string) {
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  }).format(new Date(value));
}

function PostList({ posts, emptyMessage, viewPostLabel }: Readonly<{ posts: ProfilePost[]; emptyMessage: string; viewPostLabel: string }>) {
  const { t } = useI18n();
  if (!posts.length) {
    return <div className="card-surface p-6 text-sm text-ink-600">{emptyMessage}</div>;
  }

  return (
    <div className="space-y-4">
      {posts.map((post) => (
        <article key={post.id} className="dashboard-card p-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <h3 className="text-lg font-semibold text-ink-900">{post.title}</h3>
              {post.status === 'pending' ? (
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-700">{t('statusPending')}</span>
              ) : null}
              {post.status === 'rejected' ? (
                <span className="rounded-full bg-rose-100 px-2 py-0.5 text-xs font-semibold text-rose-700">{t('statusRejected')}</span>
              ) : null}
            </div>
            <span className="shrink-0 text-xs text-ink-500">{formatDate(post.created_at)}</span>
          </div>
          <p className="mt-3 line-clamp-3 text-sm leading-7 text-ink-600">{post.content}</p>
          {post.cover_media_id && (
            <div className="relative mt-3 h-48 overflow-hidden rounded-2xl">
              <CoverImage mediaId={post.cover_media_id} postId={post.id} legacy="" alt={post.title} />
            </div>
          )}
          <Link href={`/post/${post.id}`} className="mt-4 inline-flex text-sm font-semibold text-uit-700">
            {viewPostLabel}
          </Link>
        </article>
      ))}
    </div>
  );
}

function ActivityList({ comments, emptyLabel, removedPostLabel, discussionLabel }: Readonly<{ comments: ProfileComment[]; emptyLabel: string; removedPostLabel: string; discussionLabel: string }>) {
  if (!comments.length) {
    return <div className="card-surface p-6 text-sm text-ink-600">{emptyLabel}</div>;
  }

  return (
    <div className="space-y-4">
      {comments.map((comment) => (
        <article key={comment.id} className="dashboard-card p-5">
          <div className="flex items-center justify-between gap-3">
            <p className="text-sm font-semibold text-ink-900">{comment.post_title || removedPostLabel}</p>
            <span className="shrink-0 text-xs text-ink-500">{formatDate(comment.created_at)}</span>
          </div>
          <p className="mt-3 text-sm leading-7 text-ink-600">{comment.content}</p>
          <Link href={`/post/${comment.post_id}`} className="mt-4 inline-flex text-sm font-semibold text-uit-700">
            {discussionLabel}
          </Link>
        </article>
      ))}
    </div>
  );
}

function AboutPanel({ profile }: Readonly<{ profile: ProfileSummary }>) {
  const { t } = useI18n();
  return (
    <section className="dashboard-card p-6">
      <p className="eyebrow">{t('profileTabAbout')}</p>
      <h2 className="mt-3 text-2xl font-semibold tracking-tight text-ink-900">{t('profileDetailsTitle')}</h2>
      <div className="mt-6 grid gap-4 md:grid-cols-2">
        <div className="rounded-[24px] bg-uit-50 p-5">
          <p className="text-xs uppercase tracking-[0.28em] text-ink-400">{t('profileBio')}</p>
          <p className="mt-3 text-sm leading-7 text-ink-600">{profile.bio || t('profileNoBio')}</p>
        </div>
        <div className="rounded-[24px] bg-uit-50 p-5">
          <p className="text-xs uppercase tracking-[0.28em] text-ink-400">{t('profileMajor')}</p>
          <p className="mt-3 text-sm leading-7 text-ink-600">{profile.major || t('profileNotSet')}</p>
        </div>
        <div className="rounded-[24px] bg-uit-50 p-5">
          <p className="text-xs uppercase tracking-[0.28em] text-ink-400">{t('profileAcademicYear')}</p>
          <p className="mt-3 text-sm leading-7 text-ink-600">{profile.academic_year || t('profileNotSet')}</p>
        </div>
        <div className="rounded-[24px] bg-uit-50 p-5">
          <p className="text-xs uppercase tracking-[0.28em] text-ink-400">{t('profileCareerGoal')}</p>
          <p className="mt-3 text-sm leading-7 text-ink-600">{profile.career_goal || t('profileNotSet')}</p>
        </div>
        <div className="rounded-[24px] bg-uit-50 p-5 md:col-span-2">
          <p className="text-xs uppercase tracking-[0.28em] text-ink-400">{t('profileInterestTags')}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {profile.interest_tags?.length ? (
              profile.interest_tags.map((tag) => (
                <span key={tag} className="rounded-full bg-uit-100/70 px-2.5 py-1 text-xs font-medium text-uit-700">
                  #{tag}
                </span>
              ))
            ) : (
              <p className="text-sm text-ink-600">{t('profileNotSet')}</p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

export default function Profile() {
  const params = useParams<{ id?: string; username?: string }>();
  const { pushToast } = useToast();
  const { t } = useI18n();
  const { isCheckingAuth, userEmail, sessionError } = useAuthGuard();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const [searchQuery, setSearchQuery] = useState('');
  const router = useRouter();
  const requestedTab = useSearchParams().get('tab');
  const [retry, setRetry] = useState(0);
  const [profile, setProfile] = useState<ProfileSummary | null>(null);
  const [posts, setPosts] = useState<ProfilePost[]>([]);
  const [comments, setComments] = useState<ProfileComment[]>([]);
  const [bookmarks, setBookmarks] = useState<ProfilePost[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const handleCloseMobileSidebar = useCallback(() => setIsMobileSidebarOpen(false), [setIsMobileSidebarOpen]);
  const handleToggleSidebarCollapse = useCallback(() => setIsSidebarCollapsed((prev) => !prev), [setIsSidebarCollapsed]);
  const handleOpenMobileSidebar = useCallback(() => setIsMobileSidebarOpen(true), [setIsMobileSidebarOpen]);

  const username = params.username || params.id || '';

  useEffect(() => {
    if (!username) {
      return;
    }

    let isMounted = true;

    const loadProfile = async () => {
      setLoading(true);
      setError('');
      try {
        const [myProfile, userProfile, userPosts, userComments] = await Promise.all([
          getMyProfile(),
          getUserProfile(username),
          getUserPosts(username),
          getUserComments(username),
        ]);

        if (!isMounted) {
          return;
        }

        setProfile(userProfile);
        setPosts(userPosts.filter((post) => post.status !== 'deleted'));
        setComments(userComments);

        if (userProfile.is_current_user) {
          const savedPosts = await getUserBookmarks();
          if (isMounted) {
            setProfile((prev) => (prev ? { ...prev, id: myProfile.id } : prev));
            setBookmarks(savedPosts.filter((post) => post.status !== 'deleted'));
          }
        } else {
          setBookmarks([]);
        }
      } catch (loadError) {
        const message =
          typeof loadError === 'object' &&
          loadError !== null &&
          'response' in loadError &&
          typeof loadError.response === 'object' &&
          loadError.response !== null &&
          'data' in loadError.response &&
          typeof loadError.response.data === 'object' &&
          loadError.response.data !== null &&
          'detail' in loadError.response.data
            ? String(loadError.response.data.detail)
            : LOAD_FAILED;
        if (isMounted) {
          setError(message);
        }
      } finally {
        if (isMounted) {
          setLoading(false);
        }
      }
    };

    void loadProfile();
    return () => {
      isMounted = false;
    };
  }, [username, retry]);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth || loading) {
    return (
      <main className="flex min-h-screen items-center justify-center px-4">
        <div className="inline-flex items-center gap-3 rounded-2xl shadow-card bg-forum-surface px-5 py-4 text-sm font-medium text-ink-700">
          <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-uit-600" />
          {t('profileLoading')}
        </div>
      </main>
    );
  }

  const sidebarOffsetClass = isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60';

  if (error || !profile) {
    return (
      <main className="flex min-h-screen items-center justify-center px-4">
        <div className="card-surface max-w-xl p-6">
          <h1 className="text-2xl font-bold text-ink-900">{t('profileUnavailable')}</h1>
          <p className="mt-3 text-sm text-ink-600">{error === LOAD_FAILED ? t('profileLoadThisFailed') : error || t('profileNotFound')}</p>
          <button type="button" className="mt-3 underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button>
        </div>
      </main>
    );
  }

  const isCurrentUser = profile.is_current_user;
  const tab: ProfileTab = requestedTab === 'activity' || requestedTab === 'about' ||
    (requestedTab === 'bookmarks' && isCurrentUser) ? requestedTab : 'posts';

  return (
    <main className="min-h-screen">
      <Sidebar
        isCollapsed={isSidebarCollapsed}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={handleCloseMobileSidebar}
        onToggleCollapse={handleToggleSidebarCollapse}
      />
      <Topbar
        isSidebarCollapsed={isSidebarCollapsed}
        onOpenMobileSidebar={handleOpenMobileSidebar}
        userEmail={userEmail}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
      />
      <div className={`px-4 py-6 transition-[margin] duration-300 ease-in-out ${sidebarOffsetClass}`}>
        <div className="mx-auto max-w-[1100px]">
          <section className="space-y-5">
            <ProfileHeader
              user={profile}
              isCurrentUser={isCurrentUser}
              isFollowing={profile.is_following}
              onToggleFollow={(nextFollowing) => {
                setProfile((prev) =>
                  prev
                    ? {
                        ...prev,
                        is_following: nextFollowing,
                        followers_count: prev.followers_count + (nextFollowing ? 1 : -1),
                      }
                    : prev
                );
                pushToast(nextFollowing ? `Following @${profile.username}` : `Unfollowed @${profile.username}`);
              }}
            />
            <ProfileTabs
              value={tab}
              showBookmarks={isCurrentUser}
              onChange={(next) => router.push(next === 'posts' ? window.location.pathname : '?tab=' + next, { scroll: false })}
            />

            {tab === 'posts' ? <PostList posts={posts} emptyMessage={t('profileNoPostsYet')} viewPostLabel={t('profileViewPost')} /> : null}
            {tab === 'about' ? <AboutPanel profile={profile} /> : null}
            {tab === 'activity' ? (
              <ActivityList
                comments={comments}
                emptyLabel={t('profileNoActivity')}
                removedPostLabel={t('profileRemovedPost')}
                discussionLabel={t('profileGoDiscussion')}
              />
            ) : null}
            {tab === 'bookmarks' ? (
              <PostList posts={bookmarks} emptyMessage={t('profileNoSavedYet')} viewPostLabel={t('profileViewPost')} />
            ) : null}
          </section>
        </div>
      </div>
    </main>
  );
}
