'use client';

import Link from 'next/link';
import { isAxiosError } from 'axios';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Skeleton from '@/shared/ui/Skeleton';
import AuthorCard from '@/features/posts/components/AuthorCard';
import PostDetail from '@/features/posts/components/PostDetail';
import RelatedPosts from '@/features/posts/components/RelatedPosts';
import { fetchCurrentUser } from '@/features/auth/api';
import { getSimilarPosts } from '@/features/feed/api';
import { getPost, bookmarkPost, unbookmarkPost, likePost, unlikePost, recordPostView } from '@/features/posts/api';
import { useI18n } from '@/shared/i18n';
import { useRealtime } from '@/shared/realtime/useRealtime';
import { getErrorDetail } from '@/shared/api/axios';
import { getUserProfile } from '@/features/users/api';
import type { ApiPost, Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { FALLBACK_AVATAR, mapAuthor, mapPost } from '@/features/posts/mappers';

function mapPostDetail(post: ApiPost): Post {
  return { ...mapPost(post), status: post.status };
}

async function loadAuthor(author: UserProfile) {
  try {
    const profile = await getUserProfile(author.username.replace(/^@/, ''));
    return { ...author, followers: profile.followers_count, isFollowing: profile.is_following };
  } catch {
    return author;
  }
}

async function loadRelatedPosts(postId: number) {
  try {
    const similar = await getSimilarPosts(postId, { limit: 5, min_similarity: 0.1 });
    return (similar.items ?? []).map((item) => ({
      post: mapPostDetail(item.post),
      author: mapAuthor(item.post.author),
      similarity_score: item.similarity_score,
      similarity_reason: item.similarity_reason,
    }));
  } catch {
    return null;
  }
}

type PostDetailViewProps = {
  postId: number;
  /** Popup over the feed: no back link or side column. */
  inModal?: boolean;
  onChange?: (post: Post, liked: boolean, bookmarked: boolean) => void;
};

export default function PostDetailView({ postId, inModal = false, onChange }: Readonly<PostDetailViewProps>) {
  const { t } = useI18n();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [post, setPost] = useState<Post | null>(null);
  const [author, setAuthor] = useState<UserProfile | null>(null);
  const [relatedPosts, setRelatedPosts] = useState<Array<{ post: Post; author: UserProfile }>>([]);
  const [liked, setLiked] = useState(false);
  const [bookmarked, setBookmarked] = useState(false);
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);
  const [retry, setRetry] = useState(0);
  const [relatedError, setRelatedError] = useState(false);
  const viewedPostId = useRef<number | null>(null);
  const engagementVersion = useRef(0);

  useEffect(() => {
    if (post?.id !== postId || viewedPostId.current === postId) return;
    viewedPostId.current = postId;
    void recordPostView(postId).catch(() => {});
  }, [post, postId]);

  useEffect(() => {
    if (!Number.isFinite(postId)) {
      setError(t('postInvalidId'));
      setLoading(false);
      return;
    }

    let isMounted = true;

    const loadPost = async () => {
      setLoading(true);
      setError('');
      try {
        const [postData, currentUserData] = await Promise.all([
          getPost(postId),
          fetchCurrentUser(),
        ]);

        if (!isMounted) {
          return;
        }

        setPost(mapPostDetail(postData));
        const postAuthor = await loadAuthor(mapAuthor(postData.author));
        if (!isMounted) return;
        setAuthor(postAuthor);
        setLiked(postData.is_liked);
        setBookmarked(postData.is_bookmarked);
        setCurrentUser({
          id: currentUserData.id,
          name: currentUserData.full_name || currentUserData.username || currentUserData.email,
          username: currentUserData.username || currentUserData.email,
          avatar: currentUserData.avatar_url || FALLBACK_AVATAR,
          bio: currentUserData.bio || '',
          role: currentUserData.role || 'Student',
          followers: 0,
          following: 0,
          followingIds: [],
          likedPostIds: [],
          bookmarkedPostIds: [],
          likedCommentIds: [],
          isCurrentUser: true,
        });

        if (inModal) return;
        const related = await loadRelatedPosts(postId);
        if (isMounted) {
          setRelatedError(related === null);
          setRelatedPosts(related ?? []);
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
            : t('postLoadError');
        if (isMounted) {
          setError(message);
        }
      } finally {
        if (isMounted) {
          setLoading(false);
        }
      }
    };

    void loadPost();
    return () => {
      isMounted = false;
    };
  }, [postId, t, retry, inModal]);

  useEffect(() => {
    if (post && !loading) onChange?.(post, liked, bookmarked);
  }, [post, liked, bookmarked, loading, onChange]);

  const isOwner = useMemo(() => (post ? post.authorId === currentUser?.id : false), [currentUser?.id, post]);
  const isPendingOwnerView = Boolean(post?.status === 'pending' && isOwner);

  const handleToggleLike = useCallback(async (id: number) => {
    const next = !liked;
    const seen = engagementVersion.current;
    await (next ? likePost(id) : unlikePost(id));
    setLiked(next);
    // A live counter that arrived meanwhile already includes this change.
    if (seen === engagementVersion.current) setPost((prev) => prev?.id === id ? { ...prev, likes: Math.max(0, prev.likes + (next ? 1 : -1)) } : prev);
    return next;
  }, [liked]);

  const handleToggleBookmark = useCallback(async (id: number) => {
    const next = !bookmarked;
    await (next ? bookmarkPost(id) : unbookmarkPost(id));
    setBookmarked(next);
    return next;
  }, [bookmarked]);

  const handleCommentCount = useCallback((comments: number) => {
    setPost((prev) => prev && prev.comments !== comments ? { ...prev, comments } : prev);
  }, []);

  useRealtime(post?.id === postId && !error ? `post:${postId}` : null, {
    delay: 500,
    jitter: 1000,
    onEvent: ({ type, data }) => {
      if (type === 'post.engagement') {
        engagementVersion.current += 1;
        setPost((prev) => prev && prev.id === data.post_id ? {
          ...prev, likes: Number(data.likes_count), comments: Number(data.comments_count), shares: Number(data.shares_count),
        } : prev);
        return true;
      }
      return !['post.updated', 'subscription.revoked', 'sync'].includes(type);
    },
    refresh: async () => {
      const seen = engagementVersion.current;
      try {
        const data = await getPost(postId);
        const next = mapPostDetail(data);
        setPost((prev) => {
          if (!prev || prev.id !== next.id) return prev;
          return seen === engagementVersion.current ? next : { ...next, likes: prev.likes, comments: prev.comments, shares: prev.shares };
        });
      } catch (refreshError) {
        const status = isAxiosError(refreshError) ? refreshError.response?.status : undefined;
        if (status !== 403 && status !== 404) throw refreshError;
        setError(getErrorDetail(refreshError, t('postLoadError')));
      }
    },
  });

  const retryButton = <button type="button" className="mx-2 underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button>;

  if (loading) {
    return (
      <output aria-label={t('postLoading')} className="card-surface mx-auto block w-full max-w-[760px] p-6">
        <Skeleton className="h-12 w-1/2" />
        <Skeleton className="mt-6 h-9 w-5/6" />
        <Skeleton className="mt-6 h-4 w-full" />
        <Skeleton className="mt-3 h-4 w-11/12" />
        <Skeleton className="mt-3 h-4 w-2/3" />
      </output>
    );
  }

  if (error || !post || !author) {
    return (
      <div className="card-surface mx-auto max-w-3xl p-8">
        <h1 className="text-2xl font-bold text-slate-900">{t('postLoadError')}</h1>
        <p className="mt-3 text-sm text-slate-500">{error || t('postNotFoundDesc')} {retryButton}</p>
        {inModal ? null : (
          <Link href="/feed" className="mt-5 inline-flex rounded-2xl bg-forum-primary px-4 py-2 text-sm font-semibold text-white">
            {t('postBackToFeed')}
          </Link>
        )}
      </div>
    );
  }

  const detail = (
    <>
      {isPendingOwnerView ? (
        <div className="card-surface rounded-2xl bg-amber-50 px-5 py-4 text-sm font-medium text-amber-800">
          Bài viết của bạn đang chờ duyệt. Bài chỉ hiển thị công khai sau khi admin phê duyệt.
        </div>
      ) : null}
      <PostDetail
        post={post}
        author={author}
        currentUser={currentUser}
        isOwner={isOwner}
        liked={liked}
        bookmarked={bookmarked}
        onLikeToggle={handleToggleLike}
        onBookmarkToggle={handleToggleBookmark}
        onCommentCount={handleCommentCount}
      />
    </>
  );

  if (inModal) return <div className="space-y-4">{detail}</div>;

  return (
    <div className="mx-auto grid max-w-[1600px] gap-6 xl:grid-cols-[minmax(0,760px)_320px] xl:justify-center">
      <div className="space-y-4 lg:pr-2">
        <Link href="/feed" className="inline-flex text-sm font-medium text-slate-500 transition-all duration-200 hover:text-forum-primary">
          {t('postBackToFeed')}
        </Link>
        {detail}
      </div>
      <aside className="hidden h-fit space-y-4 xl:sticky xl:top-24 xl:block">
        {author.isFollowing === undefined ? (
          <p role="alert" className="card-surface p-5">{t('authorError')} {retryButton}</p>
        ) : <AuthorCard author={author} currentUserId={currentUser?.id} />}
        {relatedError ? (
          <p role="alert" className="card-surface p-5">{t('relatedError')} {retryButton}</p>
        ) : <RelatedPosts posts={relatedPosts} />}
      </aside>
    </div>
  );
}
