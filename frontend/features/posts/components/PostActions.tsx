'use client';

import { useI18n } from '@/shared/i18n';
import { memo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { BiUpvote } from 'react-icons/bi';
import { BsBookmark, BsBookmarkFill } from 'react-icons/bs';
import { FaRegComment } from 'react-icons/fa';
import { FiFlag, FiShare2 } from 'react-icons/fi';
import ReportDialog from '@/features/posts/components/ReportDialog';
import { reportPost } from '@/features/posts/api';
import type { Post } from '@/features/posts/types';
import { useToast } from '@/shared/ui/Toast';

type PostActionsProps = {
  post: Post;
  compact?: boolean;
  onCommentClick: () => void;
  liked: boolean;
  bookmarked: boolean;
  onLikeToggle: (postId: number) => Promise<boolean>;
  onBookmarkToggle: (postId: number) => Promise<boolean>;
};

function PostActions({ post, compact = false, onCommentClick, liked, bookmarked, onLikeToggle, onBookmarkToggle }: PostActionsProps) {
  const router = useRouter();
  const { pushToast } = useToast();
  const [isReportOpen, setIsReportOpen] = useState(false);
  const [isReporting, setIsReporting] = useState(false);
  const [reportError, setReportError] = useState('');
  const baseClass = compact ? 'rounded-2xl px-3 py-2 text-sm' : 'rounded-2xl px-4 py-2.5 text-sm';

  const { t } = useI18n();
  const [pending, setPending] = useState<'like' | 'bookmark' | null>(null);

  const toggle = async (action: 'like' | 'bookmark') => {
    if (pending) return;
    setPending(action);
    try {
      if (action === 'like') {
        const next = await onLikeToggle(post.id);
        pushToast(next ? t('postLiked') : t('postUnliked'));
      } else {
        const next = await onBookmarkToggle(post.id);
        pushToast(next ? t('postBookmarked') : t('postUnbookmarked'));
      }
    } catch {
      pushToast(t('actionFailed'));
    } finally {
      setPending(null);
    }
  };

  return (
    <div className="mt-4 flex flex-wrap gap-2" onClick={(event) => event.stopPropagation()}>
      <button
        type="button"
        aria-label={t('postLike')}
        aria-pressed={liked}
        disabled={pending !== null}
        onClick={() => toggle('like')}
        className={`inline-flex items-center gap-2 border transition-all duration-200 ${baseClass} ${
          liked ? 'border-uit-300 bg-uit-50 text-uit-700' : 'border-forum-border bg-forum-surface/80 text-ink-600 hover:border-uit-300 hover:text-uit-700'
        }`}
      >
        <BiUpvote className="h-4 w-4" />
        {post.likes}
      </button>
      <button
        type="button"
        aria-label={t('postComments')}
        onClick={onCommentClick}
        className={`inline-flex items-center gap-2 border border-forum-border bg-forum-surface/80 text-ink-600 transition-all duration-200 hover:border-uit-300 hover:text-uit-700 ${baseClass}`}
      >
        <FaRegComment className="h-4 w-4" />
        {post.comments}
      </button>
      <button
        type="button"
        aria-pressed={bookmarked}
        disabled={pending !== null}
        onClick={() => toggle('bookmark')}
        className={`inline-flex items-center gap-2 border transition-all duration-200 ${baseClass} ${
          bookmarked ? 'border-uit-300 bg-uit-50 text-uit-700' : 'border-forum-border bg-forum-surface/80 text-ink-600 hover:border-uit-300 hover:text-uit-700'
        }`}
      >
        {bookmarked ? <BsBookmarkFill className="h-4 w-4" /> : <BsBookmark className="h-4 w-4" />}
        {t('postSave')}
      </button>
      <button
        type="button"
        onClick={() => router.push('/post/' + post.id + '/share')}
        className={`inline-flex items-center gap-2 border border-forum-border bg-forum-surface/80 text-ink-600 transition-all duration-200 hover:border-uit-300 hover:text-uit-700 ${baseClass}`}
      >
        <FiShare2 className="h-4 w-4" />
        {t('postShare')}
      </button>
      {!compact ? (
        <>
          <button
            type="button"
            onClick={() => {
              setReportError('');
              setIsReportOpen(true);
            }}
            className={`inline-flex items-center gap-2 border border-forum-border bg-forum-surface/80 text-ink-600 transition-all duration-200 hover:border-rose-300 hover:text-rose-600 ${baseClass}`}
          >
            <FiFlag className="h-4 w-4" />
            {t('postReport')}
          </button>
          <ReportDialog
            targetLabel={t('reportTargetPost')}
            open={isReportOpen}
            loading={isReporting}
            error={reportError}
            onClose={() => {
              if (isReporting) return;
              setIsReportOpen(false);
              setReportError('');
            }}
            onSubmit={async (payload) => {
              setIsReporting(true);
              setReportError('');
              try {
                await reportPost(post.id, payload);
                setIsReportOpen(false);
                pushToast(t('reportPostSent'));
              } catch (error) {
                const detail =
                  typeof error === 'object' &&
                  error !== null &&
                  'response' in error &&
                  typeof error.response === 'object' &&
                  error.response !== null &&
                  'status' in error.response &&
                  error.response.status === 409
                    ? t('reportPostDuplicate')
                    : t('reportFailed');
                setReportError(detail);
              } finally {
                setIsReporting(false);
              }
            }}
          />
        </>
      ) : null}
    </div>
  );
}

export const PurePostActions = memo(PostActions);
export default PurePostActions;
