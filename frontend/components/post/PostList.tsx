'use client';

import { startTransition, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { FiImage, FiPlusCircle, FiSend, FiZap } from 'react-icons/fi';
import FeedFilter from '@/components/feed/FeedFilter';
import FeedSort from '@/components/feed/FeedSort';
import FeedTabs from '@/components/feed/FeedTabs';
import PostCard from '@/components/post/PostCard';
import Avatar from '@/components/ui/Avatar';
import Button from '@/components/ui/Button';
import Skeleton from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { getStoredUser } from '@/lib/axios';
import { createPost, getFeed, getTags as getAllTags } from '@/lib/forumApi';
import { useI18n } from '@/lib/i18n';
import { getMyProfile } from '@/lib/profileApi';
import { FeedMode, SortOption, Post, UserProfile } from '@/lib/types';

type PostListProps = {
  searchQuery?: string;
  initialFeedMode?: FeedMode;
};

const FALLBACK_AVATAR = '/images/uit.png';
const INITIAL_FEED_PAGE_SIZE = 16;
const QUICK_TAG_LIMIT = 5;
const pendingPostMessage = {
  en: 'Post submitted for moderation.',
  vi: 'Bài viết đã được gửi và đang chờ duyệt.',
};
let cachedTags: string[] | null = null;

function parseInterestTags(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((item) => String(item).trim().toLowerCase()).filter(Boolean);
  }
  if (typeof raw === 'string') {
    return raw.split(',').map((item) => item.trim().toLowerCase()).filter(Boolean);
  }
  return [];
}

function mapAuthor(author: {
  id: string;
  username: string | null;
  full_name: string;
  avatar_url: string | null;
  bio: string | null;
  role: string;
}): UserProfile {
  const resolvedUsername = author.username || author.id;
  return {
    id: author.id,
    name: author.full_name || resolvedUsername,
    username: resolvedUsername,
    avatar: author.avatar_url || FALLBACK_AVATAR,
    bio: author.bio || '',
    role: author.role || 'Student',
    followers: 0,
    following: 0,
    followingIds: [],
    likedPostIds: [],
    bookmarkedPostIds: [],
    likedCommentIds: [],
  };
}

function mapPost(post: any): Post {
  return {
    id: post.id,
    authorId: post.user_id,
    title: post.title,
    content: post.content,
    excerpt: `${post.content.slice(0, 120)}${post.content.length > 120 ? '...' : ''}`,
    tags: post.tags || [],
    image: post.cover_image || '',
    createdAt: post.created_at,
    likes: post.likes_count || 0,
    comments: post.comments_count || 0,
    shares: post.shares_count || 0,
    views: post.views_count || 0,
    trendingScore: post.trending_score || 0,
  };
}

export default function PostList({ searchQuery = '', initialFeedMode = 'for-you' }: PostListProps) {
  const router = useRouter();
  const { pushToast } = useToast();
  const { locale, t } = useI18n();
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
  const [quickPostTitle, setQuickPostTitle] = useState('');
  const [quickPostContent, setQuickPostContent] = useState('');
  const [quickSelectedTags, setQuickSelectedTags] = useState<string[]>([]);
  const [quickPostSubmitting, setQuickPostSubmitting] = useState(false);
  const sentinelRef = useRef<HTMLDivElement>(null);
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
    let isMounted = true;

    const loadFeed = async () => {
      setLoading(true);
      setError('');
      try {
        const [response, allTags] = await Promise.all([
          getFeed({
            page: 1,
            pageSize: INITIAL_FEED_PAGE_SIZE,
            search: searchQuery,
            tag: activeTag,
            mode: feedMode,
            sort: sortBy,
          }),
          cachedTags ? Promise.resolve(cachedTags.map((name) => ({ id: 0, name, slug: name }))) : getAllTags(),
        ]);
        if (!isMounted) {
          return;
        }

        const mappedPosts = response.items.map(mapPost);
        const mappedUsers = response.items.reduce<Record<string, UserProfile>>((acc, item) => {
          acc[item.author.id] = mapAuthor(item.author);
          return acc;
        }, storedUser
          ? {
              [storedUser.id]: {
                id: storedUser.id,
                name: storedUser.full_name || storedUser.username || storedUser.email,
                username: storedUser.username || storedUser.email,
                avatar: storedUser.avatar_url || FALLBACK_AVATAR,
                bio: storedUser.bio || '',
                role: storedUser.role || 'Student',
                followers: 0,
                following: 0,
                followingIds: [],
                likedPostIds: [],
                bookmarkedPostIds: [],
                likedCommentIds: [],
                isCurrentUser: true,
              },
            }
          : {});

        setPosts(mappedPosts);
        setUsersById(mappedUsers);
        const nextTags = Array.from(new Set(allTags.map((item) => item.name))).sort();
        cachedTags = nextTags;
        setTags(nextTags);
        setLikedPostIds(response.items.filter((item) => item.is_liked).map((item) => item.id));
        setBookmarkedPostIds(response.items.filter((item) => item.is_bookmarked).map((item) => item.id));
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
            : 'Failed to load posts.';
        if (isMounted) {
          setError(message);
          setPosts([]);
        }
      } finally {
        if (isMounted) {
          setLoading(false);
        }
      }
    };

    loadFeed();
    return () => {
      isMounted = false;
    };
  }, [activeTag, feedMode, searchQuery, sortBy, storedUser]);

  const handleSelectTag = useCallback((tag: string) => setActiveTag(tag), []);
  const handleClearTag = useCallback(() => setActiveTag(null), []);
  const handleFeedModeChange = useCallback(
    async (value: FeedMode) => {
      if (value !== 'following') {
        setFeedMode(value);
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
    },
    [pushToast, router, t]
  );
  const handleSortChange = useCallback((value: SortOption) => setSortBy(value), []);

  const handleToggleLike = useCallback(
    (postId: number) => {
      const nextLiked = !likedPostIds.includes(postId);
      setLikedPostIds((prev) => (nextLiked ? [...prev, postId] : prev.filter((id) => id !== postId)));
      setPosts((prev) =>
        prev.map((post) =>
          post.id === postId
            ? {
                ...post,
                likes: nextLiked ? post.likes + 1 : Math.max(0, post.likes - 1),
                trendingScore: nextLiked ? post.trendingScore + 4 : Math.max(0, post.trendingScore - 4),
              }
            : post
        )
      );
      import('@/lib/forumApi').then(({ likePost, unlikePost }) => nextLiked ? likePost(postId) : unlikePost(postId)).catch(() => {
        setLikedPostIds((prev) => (nextLiked ? prev.filter((id) => id !== postId) : [...prev, postId]));
        setPosts((prev) =>
          prev.map((post) =>
            post.id === postId
              ? {
                  ...post,
                  likes: nextLiked ? Math.max(0, post.likes - 1) : post.likes + 1,
                  trendingScore: nextLiked ? Math.max(0, post.trendingScore - 4) : post.trendingScore + 4,
                }
              : post
          )
        );
      });
      return nextLiked;
    },
    [likedPostIds]
  );

  const handleToggleBookmark = useCallback(
    (postId: number) => {
      const nextBookmarked = !bookmarkedPostIds.includes(postId);
      setBookmarkedPostIds((prev) => (nextBookmarked ? [...prev, postId] : prev.filter((id) => id !== postId)));
      import('@/lib/forumApi').then(({ bookmarkPost, unbookmarkPost }) => nextBookmarked ? bookmarkPost(postId) : unbookmarkPost(postId)).catch(() => {
        setBookmarkedPostIds((prev) => (nextBookmarked ? prev.filter((id) => id !== postId) : [...prev, postId]));
      });
      return nextBookmarked;
    },
    [bookmarkedPostIds]
  );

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

      const mapped = mapPost(created);
      const mappedAuthor = mapAuthor(created.author);
      setPosts((prev) => [mapped, ...prev]);
      setUsersById((prev) => ({ ...prev, [mappedAuthor.id]: mappedAuthor }));
      if (normalizedTags.length) {
        setTags((prev) => Array.from(new Set([...prev, ...normalizedTags])).sort());
      }
      setQuickPostTitle('');
      setQuickPostContent('');
      setQuickSelectedTags([]);
      pushToast(created.status === 'pending' ? pendingPostMessage[locale] : t('feedCreateSuccess'));
      router.replace(`/post/${created.id}`);
    } catch {
      pushToast(t('feedCreateError'));
    } finally {
      setQuickPostSubmitting(false);
    }
  }, [locale, pushToast, quickPostContent, quickPostSubmitting, quickSelectedTags, quickPostTitle, router, t]);

  const quickSuggestedTags = useMemo(() => {
    if (!tags.length) {
      return [];
    }
    const selected = new Set(quickSelectedTags);
    const available = tags.filter((tag) => !selected.has(tag));
    const interests = new Set(parseInterestTags(storedUser?.interest_tags));
    const preferred = available.filter((tag) => interests.has(tag.toLowerCase()));
    const others = available.filter((tag) => !interests.has(tag.toLowerCase()));
    const randomizedOthers = [...others].sort(() => Math.random() - 0.5);
    return [...preferred, ...randomizedOthers].slice(0, QUICK_TAG_LIMIT);
  }, [quickSelectedTags, storedUser, tags]);

  const visiblePosts = posts.slice(0, visibleCount);

  const loadMore = useCallback(() => {
    if (isLoadingMore || visibleCount >= posts.length) {
      return;
    }
    setIsLoadingMore(true);
    window.requestAnimationFrame(() => {
      startTransition(() => {
        setVisibleCount((prev) => prev + 4);
      });
      setIsLoadingMore(false);
    });
  }, [isLoadingMore, posts.length, visibleCount]);

  useEffect(() => {
    setVisibleCount(4);
  }, [feedMode, activeTag, sortBy, searchQuery]);

  useEffect(() => {
    const target = sentinelRef.current;
    if (!target) {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            loadMore();
          }
        });
      },
      { rootMargin: '220px' }
    );

    observer.observe(target);
    return () => observer.disconnect();
  }, [loadMore]);

  return (
    <section className="space-y-5">
      <section className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="card-surface flex items-center gap-3 px-4 py-3">
            <p className="text-sm font-semibold text-ink-800">{t('feedSettings')}</p>
          </div>
          <div className="card-surface flex items-center gap-3 px-4 py-3">
            <p className="text-sm font-semibold text-ink-800">{posts.length} {t('feedPostsCount')}</p>
          </div>
        </div>
        <div className="hidden items-center gap-3 xl:flex">
          <div className="card-surface flex items-center gap-3 px-4 py-3">
            <p className="text-sm font-semibold text-ink-800">{tags.length} {t('feedTagsCount')}</p>
          </div>
          <div className="card-surface flex items-center gap-3 px-4 py-3">
            <p className="text-sm font-semibold text-ink-800">{bookmarkedPostIds.length} {t('feedSavedCount')}</p>
          </div>
        </div>
      </section>

      <section className="dashboard-card overflow-hidden p-5">
        <div className="flex items-start gap-4">
          <Avatar src={currentUser?.avatar || FALLBACK_AVATAR} alt={currentUser?.name || 'Current user'} size={52} />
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
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-[0.2em] text-ink-500">Tags</p>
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
              <button
                type="button"
                className="inline-flex items-center gap-2 rounded-2xl border border-uit-100 bg-white/80 px-4 py-2.5 text-sm font-semibold text-ink-700 transition-all duration-200 hover:border-uit-300 hover:bg-uit-50"
              >
                <FiImage className="h-4 w-4 text-uit-700" />
                {t('feedAddMedia')}
              </button>
              <button
                type="button"
                className="inline-flex items-center gap-2 rounded-2xl border border-uit-100 bg-white/80 px-4 py-2.5 text-sm font-semibold text-ink-700 transition-all duration-200 hover:border-uit-300 hover:bg-uit-50"
              >
                <FiZap className="h-4 w-4 text-uit-700" />
                {t('feedAiDraft')}
              </button>
            </div>
          </div>
        </div>
      </section>

      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        <FeedTabs value={feedMode} onChange={handleFeedModeChange} />
        <FeedSort value={sortBy} onChange={handleSortChange} />
      </div>

      <FeedFilter tags={tags} activeTag={activeTag} onSelectTag={handleSelectTag} onClear={handleClearTag} />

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
        <div className="rounded-[24px] border border-white/70 bg-white/80 px-4 py-3 text-sm text-ink-600 shadow-card">
          {t('feedSearchResults')} <span className="font-semibold text-ink-900">&quot;{searchQuery}&quot;</span>
        </div>
      ) : null}

      {!loading && error ? <div className="card-surface p-6 text-center text-sm text-rose-600">{error}</div> : null}

      {!loading && !error && !posts.length ? (
        <div className="card-surface p-6 text-center">
          <h3 className="font-semibold text-ink-900">{t('feedNoPostsTitle')}</h3>
          <p className="mt-2 text-sm text-ink-600">{t('feedNoPostsDesc')}</p>
        </div>
      ) : (
        <div className="grid gap-5 2xl:grid-cols-2">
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
                activeTag={activeTag}
                onSelectTag={handleSelectTag}
                liked={likedPostIds.includes(post.id)}
                bookmarked={bookmarkedPostIds.includes(post.id)}
                onLikeToggle={handleToggleLike}
                onBookmarkToggle={handleToggleBookmark}
              />
            );
          })}
        </div>
      )}

      {isLoadingMore ? (
        <div className="grid gap-3">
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

      <div ref={sentinelRef} className="h-6" />
    </section>
  );
}
