'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { FiChevronUp, FiPlusCircle, FiSend } from 'react-icons/fi';
import FeedFilter from '@/features/feed/components/FeedFilter';
import FeedSort from '@/features/feed/components/FeedSort';
import FeedTabs from '@/features/feed/components/FeedTabs';
import TrendingTags from '@/features/feed/components/TrendingTags';
import PostCard from '@/features/posts/PostCard';
import PostModal from '@/features/posts/components/PostModal';
import Avatar from '@/shared/ui/Avatar';
import Button from '@/shared/ui/Button';
import Skeleton from '@/shared/ui/Skeleton';
import { useToast } from '@/shared/ui/Toast';
import { getStoredUser } from '@/shared/api/axios';
import { getTags as getAllTags } from '@/features/tags/api';
import { createPost, likePost, unlikePost, bookmarkPost, unbookmarkPost } from '@/features/posts/api';
import { getFeed } from '@/features/feed/api';
import { useI18n } from '@/shared/i18n';
import { getMyProfile } from '@/features/users/api';
import type { FeedMode, SortOption } from '@/features/feed/types';
import type { Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { FALLBACK_AVATAR, mapAuthor, mapPost } from '@/features/posts/mappers';

type PostListProps = {
  searchQuery?: string;
  initialFeedMode?: FeedMode;
  openPostId?: number | null;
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

export default function PostList({ searchQuery = '', initialFeedMode = 'for-you', openPostId = null }: PostListProps) {
  const router = useRouter();
  const { pushToast } = useToast();
  const { t } = useI18n();
  const [posts, setPosts] = useState<Post[]>([]);
  const [usersById, setUsersById] = useState<Record<string, UserProfile>>({});
  const [tags, setTags] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedMode, setFeedMode] = useState<FeedMode>(initialFeedMode);
  const [activeTag, setActiveTag] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<SortOption>('latest');
  const [visibleCount, setVisibleCount] = useState(4);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [likedPostIds, setLikedPostIds] = useState<number[]>([]);
  const [bookmarkedPostIds, setBookmarkedPostIds] = useState<number[]>([]);
  // null until first opened, so collapsing returns focus to the prompt but page load does not take it.
  const [composerOpen, setComposerOpen] = useState<boolean | null>(null);
  const [quickPostTitle, setQuickPostTitle] = useState('');
  const [quickPostContent, setQuickPostContent] = useState('');
  const [quickSelectedTags, setQuickSelectedTags] = useState<string[]>([]);
  const [quickPostSubmitting, setQuickPostSubmitting] = useState(false);
  const [tagsFailed, setTagsFailed] = useState(false);
  const [tagsLoading, setTagsLoading] = useState(true);
  const [tagsRetry, setTagsRetry] = useState(0);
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
    setFeedMode(initialFeedMode);
  }, [initialFeedMode]);

  useEffect(() => {
    let active = true;
    setTagsLoading(true);
    setTagsFailed(false);
    getAllTags()
      .then((items) => {
        if (active) setTags(Array.from(new Set(items.map((item) => item.name))).sort((a, b) => a.localeCompare(b)));
      })
      .catch(() => { if (active) setTagsFailed(true); })
      .finally(() => { if (active) setTagsLoading(false); });
    return () => { active = false; };
  }, [tagsRetry]);

  useEffect(() => {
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
      const filters = { search: searchQuery, tag: activeTag, mode: feedMode, sort: sortBy };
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
  }, [activeTag, feedMode, searchQuery, sortBy]);

  const handleSelectTag = useCallback((tag: string) => setActiveTag((current) => current === tag ? null : tag), []);
  const handleClearTag = useCallback(() => setActiveTag(null), []);
  const handleFeedModeChange = useCallback(
    async (value: FeedMode) => {
      // Keep the tab in the URL so reload and Back from a post restore it.
      const syncUrl = () => {
        const params = new URLSearchParams(window.location.search);
        if (value === 'for-you') params.delete('tab');
        else params.set('tab', value);
        router.replace(params.size ? `/feed?${params}` : '/feed', { scroll: false });
      };
      if (value !== 'following') {
        setFeedMode(value);
        syncUrl();
        return;
      }

      try {
        const myProfile = await getMyProfile();
        if (myProfile.following_count <= 0) {
          pushToast(t('feedFollowingEmpty'));
          setFeedMode('for-you');
          router.replace('/feed');
          return;
        }
      } catch {
        // Fall back to normal following mode when profile check fails.
      }

      setFeedMode('following');
      syncUrl();
    },
    [pushToast, router, t]
  );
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

  // The open post lives in the URL, so Back closes it and the link can be shared.
  const openedHere = useRef(false);
  const handleOpenPost = useCallback((postId: number) => {
    const params = new URLSearchParams(window.location.search);
    params.set('post', String(postId));
    openedHere.current = true;
    window.history.pushState(null, '', `/feed?${params}`);
  }, []);
  const handleClosePost = useCallback(() => {
    if (openedHere.current) {
      openedHere.current = false;
      window.history.back();
      return;
    }
    const params = new URLSearchParams(window.location.search);
    params.delete('post');
    window.history.replaceState(null, '', params.size ? `/feed?${params}` : '/feed');
  }, []);
  const handlePostChange = useCallback((changed: Post, liked: boolean, bookmarked: boolean) => {
    const withId = (ids: number[], on: boolean) => on ? [...new Set([...ids, changed.id])] : ids.filter((id) => id !== changed.id);
    setPosts((items) => items.map((item) => item.id === changed.id ? { ...item, likes: changed.likes, comments: changed.comments } : item));
    setLikedPostIds((ids) => withId(ids, liked));
    setBookmarkedPostIds((ids) => withId(ids, bookmarked));
  }, []);

  const tagsByInterest = useMemo(() => {
    const interests = new Set(parseInterestTags(storedUser?.interest_tags));
    const isInterest = (tag: string) => interests.has(tag.toLowerCase());
    return [...tags.filter(isInterest), ...tags.filter((tag) => !isInterest(tag))];
  }, [storedUser, tags]);
  const quickSuggestedTags = useMemo(
    () => [...new Set([...quickSelectedTags, ...tagsByInterest])].slice(0, QUICK_TAG_LIMIT),
    [quickSelectedTags, tagsByInterest]
  );

  const visiblePosts = posts.slice(0, visibleCount);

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

  return (
    <div className="flex items-start gap-5">
      <section className="min-w-0 flex-1 space-y-5">
        <section className="dashboard-card overflow-hidden p-4 sm:p-5">
          <div className="flex items-center gap-3">
            <div className="shrink-0">
              <Avatar src={currentUser?.avatar || FALLBACK_AVATAR} alt={currentUser?.name || t('feedCurrentUser')} size={40} />
            </div>
            {composerOpen ? (
              <input
                type="text"
                value={quickPostTitle}
                onChange={(event) => setQuickPostTitle(event.target.value)}
                placeholder={t('feedQuickTitlePlaceholder')}
                aria-label={t('feedQuickTitlePlaceholder')}
                className="min-w-0 flex-1 rounded-xl field px-3 py-2 text-sm font-medium text-ink-800"
              />
            ) : (
              <button
                type="button"
                autoFocus={composerOpen === false}
                onClick={() => setComposerOpen(true)}
                className="min-h-11 min-w-0 flex-1 truncate rounded-xl bg-uit-100/70 hover:bg-uit-200 px-3 py-2 text-left text-sm text-ink-500 transition-colors"
              >
                {quickPostTitle.trim() || quickPostContent.trim() || t('feedQuickContentPlaceholder')}
              </button>
            )}
            {composerOpen ? (
              <button
                type="button"
                onClick={() => setComposerOpen(false)}
                aria-label={t('feedCollapseComposer')}
                title={t('feedCollapseComposer')}
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-ink-600 transition-colors hover:bg-uit-50 hover:text-uit-700"
              >
                <FiChevronUp aria-hidden className="h-5 w-5" />
              </button>
            ) : null}
          </div>
          {composerOpen ? (
            <div className="grid motion-safe:animate-expand">
              {/* Padding leaves room for the focus ring inside the clipped area. */}
              <div className="-mx-1 min-h-0 overflow-hidden px-1 pb-1">
                <textarea
                  autoFocus
                  value={quickPostContent}
                  onChange={(event) => setQuickPostContent(event.target.value)}
                  placeholder={t('feedQuickContentPlaceholder')}
                  aria-label={t('feedQuickContentPlaceholder')}
                  rows={2}
                  className="mt-3 block min-h-[76px] w-full resize-y rounded-2xl field px-3 py-2.5 text-sm leading-6 text-ink-700"
                />
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 pt-3">
                  {tags.length > 0 && (
                    <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                      <span className="mr-1 text-xs font-medium text-ink-500">{t('feedTags')}</span>
                      {quickSuggestedTags.map((tag) => {
                        const active = quickSelectedTags.includes(tag);
                        return (
                          <button
                            key={`quick-tag-${tag}`}
                            type="button"
                            aria-pressed={active}
                            onClick={() =>
                              setQuickSelectedTags((prev) =>
                                prev.includes(tag) ? prev.filter((item) => item !== tag) : [...prev, tag]
                              )
                            }
                            className={`max-w-full break-words rounded-full px-2.5 py-1 text-xs font-medium transition-colors ${
                              active
                                ? 'bg-uit-200 text-uit-800'
                                : 'bg-uit-100/70 hover:bg-uit-200 text-ink-500'
                            }`}
                          >
                            #{tag}
                          </button>
                        );
                      })}
                    </div>
                  )}
                  <div className="ml-auto flex w-full items-center justify-end gap-2 sm:w-auto">
                    <Button className="gap-2" variant="ghost" onClick={() => router.push('/create')}>
                      <FiPlusCircle className="h-4 w-4 shrink-0" />
                      {t('feedOpenFullComposer')}
                    </Button>
                    <Button
                      className="shrink-0 gap-2"
                      onClick={handleQuickCreatePost}
                      disabled={!quickPostContent.trim() || quickPostSubmitting}
                    >
                      <FiSend className="h-4 w-4" />
                      {quickPostSubmitting ? t('feedPublishing') : t('feedPublish')}
                    </Button>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </section>

        <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
          <FeedTabs value={feedMode} onChange={handleFeedModeChange} />
          <FeedSort value={sortBy} onChange={handleSortChange} />
        </div>

        {tagsLoading && <output>{t('tagsLoading')}</output>}
        {!tagsLoading && !tagsFailed && !tags.length && <p>{t('tagsEmpty')}</p>}
        {tagsFailed && (
          <p role="alert" className="text-rose-600">
            {t('tagsError')} <button type="button" className="underline" onClick={() => setTagsRetry((n) => n + 1)}>{t('retry')}</button>
          </p>
        )}
        {tags.length || activeTag ? (
          <FeedFilter tags={tagsByInterest} activeTag={activeTag} onSelectTag={handleSelectTag} onClear={handleClearTag} />
        ) : null}

        {loading ? (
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
        ) : searchQuery ? (
          <div className="rounded-[24px] shadow-card bg-forum-surface/80 px-4 py-3 text-sm text-ink-600">
            {t('feedSearchResults')} <span className="font-semibold text-ink-900">&quot;{searchQuery}&quot;</span>
          </div>
        ) : null}

        {!loading && !error && !posts.length ? (
          <div className="card-surface p-6 text-center">
            <h3 className="font-semibold text-ink-900">{t('feedNoPostsTitle')}</h3>
            <p className="mt-2 text-sm text-ink-600">{t('feedNoPostsDesc')}</p>
          </div>
        ) : (
          <div className="grid gap-5 md:grid-cols-2">
            {!loading && visiblePosts.map((post) => {
              const author = usersById[post.authorId];
              if (!author) {
                return null;
              }

              return (
                <PostCard
                  key={post.id}
                  post={post}
                  author={author}
                  activeTag={activeTag}
                  onSelectTag={handleSelectTag}
                  liked={likedPostIds.includes(post.id)}
                  bookmarked={bookmarkedPostIds.includes(post.id)}
                  onLikeToggle={handleToggleLike}
                  onBookmarkToggle={handleToggleBookmark}
                  onOpen={handleOpenPost}
                />
              );
            })}
          </div>
        )}

        {isLoadingMore ? (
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

        {error && (
          <div role="alert" className="card-surface p-6 text-center text-sm text-rose-600">
            {error === LOAD_FAILED ? t('feedLoadFailed') : error}
            <button type="button" className="ml-3 font-semibold underline" onClick={() => requestNext.current?.()}>
              {t('retry')}
            </button>
          </div>
        )}
        <div ref={sentinelRef} className="h-6" />
      </section>
      <TrendingTags activeTag={activeTag} onSelectTag={handleSelectTag} />
      {openPostId ? <PostModal key={openPostId} postId={openPostId} onClose={handleClosePost} onChange={handlePostChange} /> : null}
    </div>
  );
}
