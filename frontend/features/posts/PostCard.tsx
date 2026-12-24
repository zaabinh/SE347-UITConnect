'use client';

import { memo, useCallback } from 'react';
import Image from 'next/image';
import { useRouter } from 'next/navigation';
import { FiEye, FiTrendingUp } from 'react-icons/fi';
import { PurePostActions } from '@/features/posts/components/PostActions';
import Tag from '@/shared/ui/Tag';
import { formatRelativeTime } from '@/shared/dateTime';
import type { Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';

type PostCardProps = {
  post: Post;
  author: UserProfile;
  activeTag?: string | null;
  availableTags: readonly string[];
  onSelectTag?: (tag: string) => void;
  liked: boolean;
  bookmarked: boolean;
  onLikeToggle: (postId: number) => Promise<boolean>;
  onBookmarkToggle: (postId: number) => Promise<boolean>;
};

function PostCard({ post, author, activeTag, availableTags, onSelectTag, liked, bookmarked, onLikeToggle, onBookmarkToggle }: Readonly<PostCardProps>) {
  const router = useRouter();
  const handleOpenPost = useCallback(() => router.push(`/post/${post.id}`), [post.id, router]);
  const handleCommentClick = useCallback(() => router.push(`/post/${post.id}`), [post.id, router]);

  return (
    <article className="dashboard-card content-auto overflow-hidden p-5 transition-all duration-300 hover:-translate-y-1">
      <header className="mb-4 flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <Image src={author.avatar} alt={author.name} width={48} height={48} sizes="48px" className="rounded-full border border-white/70 object-cover shadow-sm" />
          <div>
            <p className="text-sm font-semibold text-ink-900">{author.name}</p>
            <p className="text-xs text-ink-500">
              {author.role} · {formatRelativeTime(post.createdAt)}
            </p>
          </div>
        </div>
      </header>

      <button type="button" onClick={handleOpenPost} className="mt-4 block text-left text-2xl font-semibold tracking-tight text-ink-900 transition-all duration-200 hover:text-uit-700">
        {post.title}
      </button>
      <p className="mt-3 text-sm leading-7 text-ink-600">{post.excerpt}</p>

      <div className="mt-3 flex flex-wrap gap-2">
        {post.tags.map((tag) => (
          <Tag key={`${post.id}-${tag}`} label={tag} active={activeTag === tag} onClick={onSelectTag && availableTags.includes(tag) ? () => onSelectTag(tag) : undefined} />
        ))}
      </div>

      {post.image ? (
        <div className="relative mt-5 h-64 overflow-hidden rounded-[26px]">
          <Image src={post.image} alt={post.title} fill sizes="(max-width: 1280px) 100vw, 900px" loading="lazy" className="object-cover" />
        </div>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-3 text-xs font-medium text-ink-500">
        <span className="inline-flex items-center gap-1 rounded-full bg-white/70 px-3 py-1.5">
          <FiTrendingUp className="h-4 w-4 text-uit-700" />
          Score {post.trendingScore}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-white/70 px-3 py-1.5">
          <FiEye className="h-4 w-4 text-uit-700" />
          {post.views} views
        </span>
      </div>

      <PurePostActions
        post={post}
        compact
        liked={liked}
        bookmarked={bookmarked}
        onLikeToggle={onLikeToggle}
        onBookmarkToggle={onBookmarkToggle}
        onCommentClick={handleCommentClick}
      />
    </article>
  );
}

export default memo(PostCard);
