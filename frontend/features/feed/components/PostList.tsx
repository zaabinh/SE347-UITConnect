'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import FeedFilter from '@/features/feed/components/FeedFilter';
import QuickComposer from '@/features/feed/components/QuickComposer';
import TagsPanel from '@/features/feed/components/TagsPanel';
import PostCard from '@/features/posts/PostCard';
import PostModal from '@/features/posts/PostModal';
import Skeleton from '@/shared/ui/Skeleton';
import { getStoredUser } from '@/shared/api/axios';
import type { CatalogTag } from '@/features/tags/useTagCatalog';
import { likePost, unlikePost, bookmarkPost, unbookmarkPost } from '@/features/posts/api';
import { getFeed } from '@/features/feed/api';
import { useI18n } from '@/shared/i18n';
import type { FeedMode, SortOption } from '@/features/feed/types';
import type { Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { mapAuthor, mapPost } from '@/features/posts/mappers';

type PostListProps = {
  searchQuery: string;
  sortBy: SortOption;
  feedMode: FeedMode;
  catalog: CatalogTag[];
  activeTag?: CatalogTag;
  tagPage: boolean;
  blocked: boolean;
  onSelectTag: (name: string) => void;
  onClearTag: () => void;
  openPostId: number | null;
};

const INITIAL_FEED_PAGE_SIZE = 16;
// Marker for the generic load error; translated at render so switching language needs no refetch.
const LOAD_FAILED = 'load-failed';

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

function SkeletonCards({ count }: Readonly<{ count: number }>) {
  return (
    <div className="grid gap-5 md:grid-cols-2">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="card-surface p-5">
          <Skeleton className="h-5 w-1/3" />
          <Skeleton className="mt-4 h-4 w-full" />
          <Skeleton className="mt-2 h-4 w-5/6" />
          <Skeleton className="mt-5 h-48 w-full rounded-2xl" />
        </div>
      ))}
    </div>
  );
}

export default function PostList({
  searchQuery = '', sortBy = 'latest', feedMode = 'for-you', catalog = [], activeTag, tagPage, blocked, onSelectTag, onClearTag, openPostId,
}: Readonly<PostListProps>) {
  const tags = useMemo(() => catalog.map((tag) => tag.name), [catalog]);
  const tagSlug = activeTag?.slug;
  const { t } = useI18n();
  const [posts, setPosts] = useState<Post[]>([]);
  const [usersById, setUsersById] = useState<Record<string, UserProfile>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [visibleCount, setVisibleCount] = useState(4);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [likedPostIds, setLikedPostIds] = useState<number[]>([]);
  const [bookmarkedPostIds, setBookmarkedPostIds] = useState<number[]>([]);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const requestNext = useRef<(() => void) | null>(null);
  const refreshTrending = useRef<(() => void) | null>(null);
  const storedUser = useMemo(() => getStoredUser(), []);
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

  // The open post lives in the URL, so Back closes it and the link can be shared.
  const openedHere = useRef(false);
  const handleOpenPost = useCallback((postId: number) => {
    const params = new URLSearchParams(window.location.search);
    params.set('post', String(postId));
    openedHere.current = true;
    window.history.pushState(null, '', `${window.location.pathname}?${params}`);
  }, []);
  const handleClosePost = useCallback(() => {
    if (openedHere.current) {
      openedHere.current = false;
      window.history.back();
      return;
    }
    const params = new URLSearchParams(window.location.search);
    params.delete('post');
    window.history.replaceState(null, '', params.size ? `${window.location.pathname}?${params}` : window.location.pathname);
  }, []);
  const handlePostChange = useCallback((changed: Post, liked: boolean, bookmarked: boolean) => {
    const withId = (ids: number[], on: boolean) => on ? [...new Set([...ids, changed.id])] : ids.filter((id) => id !== changed.id);
    setPosts((items) => items.map((item) => item.id === changed.id ? { ...item, likes: changed.likes, comments: changed.comments } : item));
    setLikedPostIds((ids) => withId(ids, liked));
    setBookmarkedPostIds((ids) => withId(ids, bookmarked));
  }, []);

  const { favoriteTags, tagsByInterest } = useMemo(() => {
    const interests = new Set(parseInterestTags(storedUser?.interest_tags));
    const isInterest = (tag: string) => interests.has(tag.toLowerCase());
    const favoriteTags = tags.filter(isInterest);
    return { favoriteTags, tagsByInterest: [...favoriteTags, ...tags.filter((tag) => !isInterest(tag))] };
  }, [storedUser, tags]);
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

  return (
    <div className="flex items-start gap-5">
      <section className="min-w-0 flex-1 space-y-5">
        {!tagPage && <QuickComposer suggestedTags={tagsByInterest} />}

        {!tagPage && (tags.length || activeTag) ? (
          // The tags panel replaces these chips once there is room for it.
          <div className="xl:hidden">
            <FeedFilter tags={tagsByInterest} activeTag={activeTag?.name ?? null} onSelectTag={onSelectTag} onClear={onClearTag} />
          </div>
        ) : null}

        {!blocked && loading && <SkeletonCards count={6} />}
        {showPosts && searchQuery && (
          <div className="rounded-[24px] shadow-card bg-forum-surface/80 px-4 py-3 text-sm text-ink-600">
            {t('feedSearchResults')} <span className="font-semibold text-ink-900">&quot;{searchQuery}&quot;</span>
          </div>
        )}

        {showPosts && !error && !posts.length ? (
          <div className="card-surface p-6 text-center">
            <h3 className="font-semibold text-ink-900">{t('feedNoPostsTitle')}</h3>
            <p className="mt-2 text-sm text-ink-600">
              {t(feedMode === 'following' && !searchQuery && !activeTag ? 'feedFollowingEmpty' : 'feedNoPostsDesc')}
            </p>
          </div>
        ) : (
          <div className="grid gap-5 md:grid-cols-2">
            {showPosts && visiblePosts.map((post) => {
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
                  onOpen={handleOpenPost}
                />
              );
            })}
          </div>
        )}

        {!blocked && isLoadingMore && <SkeletonCards count={2} />}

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
      <TagsPanel
        catalog={tags}
        favorites={favoriteTags}
        postTags={posts.flatMap((post) => post.tags)}
        showFilter={!tagPage}
        activeTag={activeTag?.name ?? null}
        onSelectTag={onSelectTag}
        onClear={onClearTag}
      />
      {openPostId ? <PostModal key={openPostId} postId={openPostId} onClose={handleClosePost} onChange={handlePostChange} /> : null}
    </div>
  );
}
