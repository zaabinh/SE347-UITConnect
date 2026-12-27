'use client';

import { memo, type MouseEvent } from 'react';
import Image from 'next/image';
import CoverImage from '@/features/media/CoverImage';
import Link from 'next/link';
import { PurePostActions } from '@/features/posts/components/PostActions';
import Tag from '@/shared/ui/Tag';
import { formatRelativeTime } from '@/shared/dateTime';
import { useI18n } from '@/shared/i18n';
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
  onOpen: (postId: number) => void;
};

function PostCard({ post, author, activeTag, availableTags, onSelectTag, liked, bookmarked, onLikeToggle, onBookmarkToggle, onOpen }: Readonly<PostCardProps>) {
  const { t } = useI18n();
  const profileHref = `/profile/${author.username.replace(/^@/, '')}`;
  const openPost = () => onOpen(post.id);

  const handleTitleClick = (event: MouseEvent) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openPost();
  };

  return (
    <article className="dashboard-card relative content-auto overflow-hidden p-5">
      <header className="mb-4 flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          {/* The name links to the same page, so keyboard and screen reader users get one link. */}
          <Link href={profileHref} tabIndex={-1} aria-hidden className="relative z-10 shrink-0">
            <Image src={author.avatar} alt="" width={48} height={48} sizes="48px" className="h-12 w-12 rounded-full object-cover" />
          </Link>
          <div className="min-w-0">
            <Link href={profileHref} className="relative z-10 break-words text-sm font-semibold text-ink-900 hover:text-uit-700 hover:underline">
              {author.name}
            </Link>
            <p className="text-xs text-ink-500">
              {author.role} · {formatRelativeTime(post.createdAt)} · {post.views} {t('postViews')}
            </p>
          </div>
        </div>
      </header>

      <h2 className="break-words text-lg font-semibold leading-snug tracking-tight text-ink-900">
        {/* The link covers the whole card; the card's other controls sit above it. */}
        <Link href={`/post/${post.id}`} onClick={handleTitleClick} className="after:absolute after:inset-0 transition-colors duration-200 hover:text-uit-700">
          {post.title}
        </Link>
      </h2>
      <p className="mt-2 line-clamp-3 break-words text-sm leading-6 text-ink-600">{post.excerpt}</p>

      <div className="pointer-events-none relative z-10 mt-3 flex flex-wrap gap-2 [&_button]:pointer-events-auto">
        {post.tags.map((tag) => (
          <Tag key={`${post.id}-${tag}`} label={tag} active={activeTag === tag} onClick={onSelectTag && availableTags.includes(tag) ? () => onSelectTag(tag) : undefined} />
        ))}
      </div>

      {post.coverMediaId || post.image ? (
        <div className="relative mt-5 h-64 overflow-hidden rounded-[26px]">
          <CoverImage mediaId={post.coverMediaId} postId={post.id} legacy={post.image} alt={post.title} sizes="(max-width: 1280px) 100vw, 900px" />
        </div>
      ) : null}

      <div className="pointer-events-none relative z-10 [&_button]:pointer-events-auto">
        <PurePostActions
          post={post}
          compact
          liked={liked}
          bookmarked={bookmarked}
          onLikeToggle={onLikeToggle}
          onBookmarkToggle={onBookmarkToggle}
          onCommentClick={openPost}
        />
      </div>
    </article>
  );
}

export default memo(PostCard);
