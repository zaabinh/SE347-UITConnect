'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { FiPlusCircle, FiSend } from 'react-icons/fi';
import FeedFilter from '@/features/feed/components/FeedFilter';
import FeedSort from '@/features/feed/components/FeedSort';
import FeedTabs from '@/features/feed/components/FeedTabs';
import PostCard from '@/features/posts/PostCard';
import Avatar from '@/shared/ui/Avatar';
import Button from '@/shared/ui/Button';
import Skeleton from '@/shared/ui/Skeleton';
import { useToast } from '@/shared/ui/Toast';
import { getStoredUser } from '@/shared/api/axios';
import type { CatalogTag } from '@/features/tags/useTagCatalog';
import { createPost, likePost, unlikePost, bookmarkPost, unbookmarkPost } from '@/features/posts/api';
import { getFeed } from '@/features/feed/api';
import { useI18n } from '@/shared/i18n';
import { getMyProfile } from '@/features/users/api';
import type { FeedMode, SortOption } from '@/features/feed/types';
import type { Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { FALLBACK_AVATAR, mapAuthor, mapPost } from '@/features/posts/mappers';

type PostListProps = {
  searchQuery: string;
  feedMode: FeedMode;
  catalog: CatalogTag[];
  activeTag?: CatalogTag;
  tagPage: boolean;
  blocked: boolean;
  onSelectTag: (name: string) => void;
  onClearTag: () => void;
  onChangeMode: (mode: FeedMode) => void;
};

const INITIAL_FEED_PAGE_SIZE = 16;
// Marker for the generic load error; translated at render so switching language needs no refetch.
const LOAD_FAILED = 'load-failed';
const QUICK_TAG_LIMIT = 5;

function feedError(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail;
  return typeof detail === 'string' && detail ? detail : LOAD_FAILED;
}

function parseInterestTags(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((item) => String(item).trim().toLowerCase()).filter(Boolean);
  }
  if (typeof raw === 'string') {
    return raw.split(',').map((item) => item.trim().toLowerCase()).filter(Boolean);
  }
  return [];
}

export default function PostList({
  searchQuery = '', feedMode = 'for-you', catalog = [], activeTag, tagPage, blocked, onSelectTag, onClearTag, onChangeMode,
}: Readonly<PostListProps>) {
  const tags = useMemo(() => catalog.map((tag) => tag.name), [catalog]);
  const tagSlug = activeTag?.slug;
  const router = useRouter();
  const { pushToast } = useToast();
  const { t } = useI18n();
  const [posts, setPosts] = useState<Post[]>([]);
  const [usersById, setUsersById] = useState<Record<string, UserProfile>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [sortBy, setSortBy] = useState<SortOption>('latest');
  const [visibleCount, setVisibleCount] = useState(4);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [likedPostIds, setLikedPostIds] = useState<number[]>([]);
  const [bookmarkedPostIds, setBookmarkedPostIds] = useState<number[]>([]);
  const [quickPostTitle, setQuickPostTitle] = useState('');
  const [quickPostContent, setQuickPostContent] = useState('');
  const [quickSelectedTags, setQuickSelectedTags] = useState<string[]>([]);
  const [quickPostSubmitting, setQuickPostSubmitting] = useState(false);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const requestNext = useRef<(() => void) | null>(null);
  const refreshTrending = useRef<(() => void) | null>(null);
  const storedUser = useMemo(() => getStoredUser(), []);
  const currentUser = useMemo<UserProfile | null>(() => {
    if (!storedUser) {
      return null;
    }
    return {
      id: storedUser.id,
      name: storedUser.full_name || storedUser.username || storedUser.email,
      username: storedUser.username || storedUser.email,
      avatar: storedUser.avatar_url || FALLBACK_AVATAR,
      bio: storedUser.bio || '',
      role: storedUser.role || 'Student',
      followers: 0,
      following: 0,
      followingIds: [],
      likedPostIds,
      bookmarkedPostIds,
      likedCommentIds: [],
      isCurrentUser: true,
    };
  }, [bookmarkedPostIds, likedPostIds, storedUser]);

  useEffect(() => {
    if (blocked) return;
    // Each filter combination owns its cursor and pending request.
    let active = true;
    let pending = false;
    let refreshQueued = false;
    let page = 1;
    const seen = new Set<number>();
    setVisibleCount(4);
    setPosts([]);
    setIsLoadingMore(false);

    const fetchRows = async (refresh: boolean) => {
      const filters = { search: searchQuery, tag: tagSlug, mode: feedMode, sort: sortBy };
      // A like can move a card across pages. Refresh the loaded range in batches
      // of up to three pages (48 items, below the API limit of 50).
      const loadedPages = Math.max(1, page - 1);
      const batchSize = refresh ? Math.min(3, loadedPages) : 1;
      const response = await getFeed({ ...filters, page: refresh ? 1 : page, pageSize: batchSize * INITIAL_FEED_PAGE_SIZE });
      if (!active) return;
      const rows = [...response.items];
      if (refresh) {
        for (let batch = 2; batch <= response.meta.total_pages && rows.length < loadedPages * INITIAL_FEED_PAGE_SIZE; batch++) {
          const more = await getFeed({ ...filters, page: batch, pageSize: batchSize * INITIAL_FEED_PAGE_SIZE });
          if (!active) return;
          rows.push(...more.items);
        }
        rows.length = Math.min(rows.length, loadedPages * INITIAL_FEED_PAGE_SIZE);
      }
      return { rows, meta: response.meta, loadedPages };
    };

    const applyRows = (rows: Awaited<ReturnType<typeof getFeed>>['items'], refresh: boolean) => {
      const first = page === 1 || refresh;
      // Rankings can shift between requests. Keep earlier cards and local toggles.
      const previousIds = refresh ? new Set(seen) : null;
      if (refresh) seen.clear();
      const items = rows.filter(({ id }) => {
        if (seen.has(id)) return false;
        seen.add(id);
        return true;
      });
      const mappedPosts = items.map(mapPost);
      const authors = Object.fromEntries(items.map(({ author }) => [author.id, mapAuthor(author)]));
      const liked = items.filter((item) => item.is_liked).map((item) => item.id);
      const bookmarked = items.filter((item) => item.is_bookmarked).map((item) => item.id);
      setPosts((prev) => first ? mappedPosts : [...prev, ...mappedPosts]);
      setUsersById((prev) => first ? authors : { ...prev, ...authors });
      setLikedPostIds((prev) => first ? liked : [...prev, ...liked]);
      setBookmarkedPostIds((prev) => {
        if (previousIds) return [...prev, ...bookmarked.filter((id) => !previousIds.has(id) && !prev.includes(id))];
        return first ? bookmarked : [...prev, ...bookmarked];
      });
    };

    const finishRequest = () => {
      pending = false;
      if (!active) return;
      setLoading(false);
      setIsLoadingMore(false);
      if (refreshQueued && page > 1) {
        refreshQueued = false;
        void loadPage(true);
      }
    };

    const loadPage = async (refresh = false) => {
      if (!active || pending) return;
      pending = true;
      if (page === 1) setLoading(true);
      else setIsLoadingMore(true);
      setError('');
      try {
        const result = await fetchRows(refresh);
        if (!active || !result) return;
        applyRows(result.rows, refresh);
        const { meta, loadedPages } = result;
        if (!refresh) page = meta.page + 1;
        const hasMore = refresh ? loadedPages * INITIAL_FEED_PAGE_SIZE < meta.total
          : meta.page < meta.total_pages;
        requestNext.current = hasMore ? loadPage : null;
      } catch (loadError) {
        if (active) {
          if (refresh) requestNext.current = () => void loadPage(true);
          setError(feedError(loadError));
        }
      } finally {
        finishRequest();
      }
    };

    requestNext.current = loadPage;
    if (feedMode === 'trending' || sortBy === 'trending') {
      refreshTrending.current = () => {
        if (pending) refreshQueued = true;
        else if (page === 1) void loadPage();
        else void loadPage(true);
      };
    }
    void loadPage();
    return () => {
      active = false;
      requestNext.current = null;
      refreshTrending.current = null;
    };
  }, [blocked, tagSlug, feedMode, searchQuery, sortBy]);

  const handleFeedModeChange = useCallback(async (value: FeedMode) => {
    if (value === feedMode) return;
    if (value === 'following') {
      const origin = window.location.href;
      const profile = await getMyProfile().catch(() => null);
      if (window.location.href !== origin) return;
      if (profile && profile.following_count <= 0) {
        pushToast(t('feedFollowingEmpty'));
        onChangeMode('for-you');
        return;
      }
    }
    onChangeMode(value);
  }, [feedMode, onChangeMode, pushToast, t]);
  const handleSortChange = useCallback((value: SortOption) => setSortBy(value), []);

  const handleToggleLike = useCallback(async (postId: number) => {
    const refresh = refreshTrending.current;
    const next = !likedPostIds.includes(postId);
    await (next ? likePost(postId) : unlikePost(postId));
    if (refresh === refreshTrending.current) {
      setLikedPostIds((ids) => next ? [...new Set([...ids, postId])] : ids.filter((id) => id !== postId));
      setPosts((items) => items.map((post) => post.id === postId
        ? { ...post, likes: Math.max(0, post.likes + (next ? 1 : -1)) }
        : post));
      refresh?.();
    }
    return next;
  }, [likedPostIds]);

  const handleToggleBookmark = useCallback(async (postId: number) => {
    const next = !bookmarkedPostIds.includes(postId);
    await (next ? bookmarkPost(postId) : unbookmarkPost(postId));
    setBookmarkedPostIds((ids) => next ? [...ids, postId] : ids.filter((id) => id !== postId));
    return next;
  }, [bookmarkedPostIds]);

  const handleQuickCreatePost = useCallback(async () => {
    const content = quickPostContent.trim();
    if (!content || quickPostSubmitting) {
      return;
    }

    setQuickPostSubmitting(true);
    try {
      const normalizedTags = quickSelectedTags;
      const fallbackTitle = content.length > 70 ? `${content.slice(0, 70)}...` : content;
      const created = await createPost({
        title: quickPostTitle.trim() || fallbackTitle,
        content,
        tags: normalizedTags,
      });

      setQuickPostTitle('');
      setQuickPostContent('');
      setQuickSelectedTags([]);
      pushToast(t(created.status === 'pending' ? 'feedPending' : 'feedCreateSuccess'));
      router.replace(`/post/${created.id}`);
    } catch {
      pushToast(t('feedCreateError'));
    } finally {
      setQuickPostSubmitting(false);
    }
  }, [pushToast, quickPostContent, quickPostSubmitting, quickSelectedTags, quickPostTitle, router, t]);

  const quickSuggestedTags = useMemo(() => {
    if (!tags.length) {
      return [];
    }
    const selected = new Set(quickSelectedTags);
    const available = tags.filter((tag) => !selected.has(tag));
    const interests = new Set(parseInterestTags(storedUser?.interest_tags));
    const preferred = available.filter((tag) => interests.has(tag.toLowerCase()));
    const others = available.filter((tag) => !interests.has(tag.toLowerCase()));
    return [...quickSelectedTags, ...preferred, ...others].slice(0, QUICK_TAG_LIMIT);
  }, [quickSelectedTags, storedUser, tags]);

  const visiblePosts = posts.slice(0, visibleCount);
  const showPosts = !blocked && !loading;

  useEffect(() => {
    const target = sentinelRef.current;
    if (!target || loading || isLoadingMore || error) return;
    if (visibleCount >= posts.length && !requestNext.current) return;

    let observing = true;
    const observer = new IntersectionObserver(([entry]) => {
      if (!observing || !entry.isIntersecting) return;
      observing = false;
      observer.disconnect();
      if (visibleCount < posts.length) {
        setVisibleCount(visibleCount + 4);
      } else {
        requestNext.current?.();
      }
    }, { rootMargin: '220px' });

    observer.observe(target);
    return () => {
      observing = false;
      observer.disconnect();
    };
  }, [loading, isLoadingMore, error, visibleCount, posts.length]);

  if (blocked && tagPage) return null;

  const composer = !tagPage && (
    <section className="dashboard-card overflow-hidden p-5">
      <div className="flex items-start gap-4">
        <Avatar src={currentUser?.avatar || FALLBACK_AVATAR} alt={currentUser?.name || t('feedCurrentUser')} size={52} />
        <div className="min-w-0 flex-1">
          <div className="rounded-[26px] border border-uit-100 bg-gradient-to-r from-uit-50 via-white to-ai-cyan/10 p-4">
            <input
              type="text"
              value={quickPostTitle}
              onChange={(event) => setQuickPostTitle(event.target.value)}
              placeholder={t('feedQuickTitlePlaceholder')}
              className="w-full rounded-2xl border border-uit-100 bg-white/90 px-4 py-2.5 text-sm text-ink-700 outline-none transition-all duration-200 focus:border-uit-300"
            />
            <textarea
              value={quickPostContent}
              onChange={(event) => setQuickPostContent(event.target.value)}
              placeholder={t('feedQuickContentPlaceholder')}
              className="mt-3 min-h-[110px] w-full rounded-2xl border border-uit-100 bg-white/90 px-4 py-3 text-sm leading-7 text-ink-700 outline-none transition-all duration-200 focus:border-uit-300"
            />
            {tags.length > 0 && (
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-[0.2em] text-ink-500">{t('feedTags')}</p>
                <div className="flex flex-wrap gap-2">
                  {quickSuggestedTags.map((tag) => {
                    const active = quickSelectedTags.includes(tag);
                    return (
                      <button
                        key={`quick-tag-${tag}`}
                        type="button"
                        onClick={() =>
                          setQuickSelectedTags((prev) =>
                            prev.includes(tag) ? prev.filter((item) => item !== tag) : [...prev, tag]
                          )
                        }
                        className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                          active
                            ? 'border-uit-400 bg-uit-100 text-uit-800'
                            : 'border-uit-100 bg-white text-ink-600 hover:border-uit-300 hover:bg-uit-50'
                        }`}
                      >
                        #{tag}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
          <div className="mt-4 flex flex-wrap gap-3">
            <Button
              className="gap-2"
              onClick={handleQuickCreatePost}
              disabled={!quickPostContent.trim() || quickPostSubmitting}
            >
              <FiSend className="h-4 w-4" />
              {quickPostSubmitting ? t('feedPublishing') : t('feedPublish')}
            </Button>
            <Button className="gap-2" variant="outline" onClick={() => router.push('/create')}>
              <FiPlusCircle className="h-4 w-4" />
              {t('feedOpenFullComposer')}
            </Button>
          </div>
        </div>
      </div>
    </section>
  );

  return (
    <section className="space-y-5">
      {composer}
      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        {!tagPage && <FeedTabs value={feedMode} onChange={handleFeedModeChange} />}
        <FeedSort value={sortBy} onChange={handleSortChange} />
      </div>

      {!tagPage && (tags.length > 0 || activeTag) && (
        <FeedFilter tags={tags} activeTag={activeTag?.name ?? null} onSelectTag={onSelectTag} onClear={onClearTag} />
      )}

      {!blocked && loading && (
        <div className="grid gap-5 md:grid-cols-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="card-surface p-5">
              <Skeleton className="h-5 w-1/3" />
              <Skeleton className="mt-4 h-4 w-full" />
              <Skeleton className="mt-2 h-4 w-5/6" />
              <Skeleton className="mt-5 h-48 w-full rounded-2xl" />
            </div>
          ))}
        </div>
      )}
      {!blocked && !loading && searchQuery && (
        <div className="rounded-[24px] border border-white/70 bg-white/80 px-4 py-3 text-sm text-ink-600 shadow-card">
          {t('feedSearchResults')} <span className="font-semibold text-ink-900">&quot;{searchQuery}&quot;</span>
        </div>
      )}

      {showPosts && !error && !posts.length && (
        <div className="card-surface p-6 text-center">
          <h3 className="font-semibold text-ink-900">{t('feedNoPostsTitle')}</h3>
          <p className="mt-2 text-sm text-ink-600">{t('feedNoPostsDesc')}</p>
        </div>
      )}
      {showPosts && (
        <div className="grid gap-5 md:grid-cols-2">
          {visiblePosts.map((post) => {
            const author = usersById[post.authorId];
            if (!author) {
              return null;
            }

            return (
              <PostCard
                key={post.id}
                post={post}
                author={author}
                activeTag={activeTag?.name}
                availableTags={tags}
                onSelectTag={onSelectTag}
                liked={likedPostIds.includes(post.id)}
                bookmarked={bookmarkedPostIds.includes(post.id)}
                onLikeToggle={handleToggleLike}
                onBookmarkToggle={handleToggleBookmark}
              />
            );
          })}
        </div>
      )}

      {!blocked && isLoadingMore ? (
        <div className="grid gap-5 md:grid-cols-2">
          {Array.from({ length: 2 }).map((_, index) => (
            <div key={index} className="card-surface p-5">
              <Skeleton className="h-5 w-1/3" />
              <Skeleton className="mt-4 h-4 w-full" />
              <Skeleton className="mt-2 h-4 w-5/6" />
              <Skeleton className="mt-5 h-48 w-full rounded-2xl" />
            </div>
          ))}
        </div>
      ) : null}

      {!blocked && error && (
        <div role="alert" className="card-surface p-6 text-center text-sm text-rose-600">
          {error === LOAD_FAILED ? t('feedLoadFailed') : error}
          <button type="button" className="ml-3 font-semibold underline" onClick={() => requestNext.current?.()}>
            {t('retry')}
          </button>
        </div>
      )}
      {!blocked && <div ref={sentinelRef} className="h-6" />}
    </section>
  );
}
