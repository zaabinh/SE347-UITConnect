'use client';

import CoverImage from '@/features/media/CoverImage';
import { useRouter } from 'next/navigation';
import { PurePostActions } from '@/features/posts/components/PostActions';
import CommentSection from '@/features/posts/components/CommentSection';
import Tag from '@/shared/ui/Tag';
import { useTagCatalog, tagForName, tagHref } from '@/features/tags/useTagCatalog';
import Avatar from '@/shared/ui/Avatar';
import { formatRelativeTime } from '@/shared/dateTime';
import type { Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { useI18n } from '@/shared/i18n';

type PostDetailProps = {
  post: Post;
  author: UserProfile;
  currentUser: UserProfile | null;
  isOwner: boolean;
  liked: boolean;
  bookmarked: boolean;
  onLikeToggle: (postId: number) => Promise<boolean>;
  onBookmarkToggle: (postId: number) => Promise<boolean>;
  onCommentCount: (count: number) => void;
};

export default function PostDetail({ post, author, currentUser, isOwner, liked, bookmarked, onLikeToggle, onBookmarkToggle, onCommentCount }: Readonly<PostDetailProps>) {
  const router = useRouter();
  const { t } = useI18n();
  const catalog = useTagCatalog(post.tags.length > 0);
  const profileHref = `/profile/${author.username.replace(/^@/, '')}`;

  return (
    <div className="mx-auto max-w-[760px] space-y-6">
      <article className="card-surface rounded-[28px] p-6">
        <div className="flex items-center gap-3">
          <Avatar src={author.avatar} alt={author.name} size={52} />
          <div className="min-w-0">
            <button
              type="button"
              onClick={() => router.push(profileHref)}
              className="truncate text-left text-sm font-semibold text-slate-900 transition-all duration-200 hover:text-forum-primary"
            >
              {author.name}
            </button>
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span>{author.username}</span>
              <span>/</span>
              <span>{formatRelativeTime(post.createdAt)}</span>
              <span>/</span>
              <span>{post.views} {t('postViews')}</span>
            </div>
          </div>
        </div>

        <h1 className="mt-6 text-3xl font-bold leading-tight text-slate-900 md:text-4xl">{post.title}</h1>

        <div className="mt-4 flex flex-wrap gap-2">
          {post.tags.map((name) => {
            const tag = tagForName(catalog.tags, name);
            return <Tag key={name} label={name} href={tag && tagHref(tag.slug)} />;
          })}
          {post.tags.length > 0 && catalog.failed && (
            <p role="alert" className="w-full text-sm text-rose-600">
              {t('tagsError')} <button type="button" onClick={catalog.retry} className="underline">{t('retry')}</button>
            </p>
          )}
        </div>

        {post.coverMediaId || post.image ? (
          <div className="relative mt-6 h-80 overflow-hidden rounded-[24px]">
            <CoverImage mediaId={post.coverMediaId} postId={post.id} legacy={post.image} alt={post.title} />
          </div>
        ) : null}

        <div className="mt-6 space-y-5 text-base leading-8 text-slate-700">
          {post.content.split('\n\n').map((paragraph) => (
            <p key={paragraph}>{paragraph}</p>
          ))}
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 pt-5">
          {isOwner ? (
            <button
              type="button"
              onClick={() => router.push(`/edit/${post.id}`)}
              className="rounded-2xl bg-uit-100/70 hover:bg-uit-200 px-4 py-2 text-sm font-semibold text-slate-600 transition-all duration-200 hover:text-forum-primary"
            >
              {t('postEdit')}
            </button>
          ) : (
            <span className="text-xs uppercase tracking-[0.24em] text-slate-400">{t('postCommunity')}</span>
          )}
          <PurePostActions
            post={post}
            liked={liked}
            bookmarked={bookmarked}
            onLikeToggle={onLikeToggle}
            onBookmarkToggle={onBookmarkToggle}
            onCommentClick={() => document.getElementById(`comments-${post.id}`)?.scrollIntoView({ behavior: 'smooth' })}
          />
        </div>
      </article>

      <div id={`comments-${post.id}`}>
        <CommentSection postId={post.id} currentUser={currentUser} onCountChange={onCommentCount} />
      </div>
    </div>
  );
}
