'use client';

import { useEffect, useState } from 'react';
import Avatar from '@/shared/ui/Avatar';
import ReportDialog from '@/features/posts/components/ReportDialog';
import { formatRelativeTime } from '@/shared/dateTime';
import { deleteComment, likeComment, reportComment, unlikeComment, updateComment } from '@/features/posts/api';
import type { CommentNode } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { useToast } from '@/shared/ui/Toast';
import { useI18n } from '@/shared/i18n';

type CommentItemProps = {
  comment: CommentNode;
  depth?: number;
  postId: number;
  currentUser: UserProfile | null;
  onDeleted: () => Promise<void>;
  onReply: (parentId: number, content: string) => Promise<void>;
};

export default function CommentItem({ comment, depth = 0, postId, currentUser, onReply, onDeleted }: CommentItemProps) {
  const { t } = useI18n();
  const { pushToast } = useToast();
  const [replyValue, setReplyValue] = useState('');
  const [isReplying, setIsReplying] = useState(false);
  const [isReportOpen, setIsReportOpen] = useState(false);
  const [isReporting, setIsReporting] = useState(false);
  const [reportError, setReportError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editValue, setEditValue] = useState(comment.content);
  const [content, setContent] = useState(comment.content);
  const [liked, setLiked] = useState(comment.isLiked);
  const [likesCount, setLikesCount] = useState(comment.likesCount);

  // A realtime refresh passes new props; drafts and open editors stay untouched.
  useEffect(() => setContent(comment.content), [comment.content]);
  useEffect(() => setLiked(comment.isLiked), [comment.isLiked]);
  useEffect(() => setLikesCount(comment.likesCount), [comment.likesCount]);

  const busy = submitting || isReporting;
  const owner = currentUser?.id === comment.authorId;
  const indent = depth > 0 ? 'ml-5 pl-5' : '';
  const replies = comment.replies.length ? (
    <div className="mt-3 space-y-3">
      {comment.replies.map((reply) => (
        <CommentItem key={reply.id} comment={reply} depth={depth + 1} postId={postId}
          currentUser={currentUser} onReply={onReply} onDeleted={onDeleted} />
      ))}
    </div>
  ) : null;

  if (comment.status !== 'active') {
    return (
      <div className={indent}>
        <p className="rounded-3xl bg-uit-50 p-4 text-sm italic text-slate-500">{t('commentDeleted')}</p>
        {replies}
      </div>
    );
  }

  async function runAction(action: () => Promise<void>) {
    if (busy) return;
    setSubmitting(true);
    try {
      await action();
    } catch {
      pushToast(t('commentActionFailed'));
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleLike() {
    const result = liked ? await unlikeComment(postId, comment.id) : await likeComment(postId, comment.id);
    setLiked(result.is_liked);
    setLikesCount(result.likes_count);
  }

  async function saveEdit() {
    const result = await updateComment(postId, comment.id, editValue.trim());
    setContent(result.content);
    setLiked(result.is_liked);
    setLikesCount(result.likes_count);
    setEditing(false);
  }

  async function remove() {
    await deleteComment(postId, comment.id);
    await onDeleted();
  }

  const buttonClass = 'rounded-xl bg-uit-100/70 px-3 py-1.5 text-xs font-medium disabled:opacity-50';
  return (
    <div className={indent}>
      <div className="flex items-start gap-3 rounded-3xl bg-uit-50 p-4">
        <Avatar src={comment.author.avatar} alt={comment.author.name} size={40} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-slate-900">{comment.author.name}</p>
            <p className="text-xs text-slate-500">{comment.author.username}</p>
            <span className="text-xs text-slate-400">/</span>
            <p className="text-xs text-slate-500">{formatRelativeTime(comment.createdAt)}</p>
          </div>
          {editing ? (
            <textarea className="mt-2 min-h-20 w-full rounded-xl field px-3 py-2 text-sm"
              aria-label={t('commentEdit')} disabled={busy} value={editValue}
              onChange={(event) => setEditValue(event.target.value)} />
          ) : <p className="mt-2 text-sm leading-6 text-slate-700">{content}</p>}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button type="button" disabled={busy} aria-pressed={liked} onClick={() => runAction(toggleLike)}
              className={`${buttonClass} text-slate-600`}>
              {liked ? t('commentUnlike') : t('postLike')} ({likesCount})
            </button>
            {owner && (
              <button type="button" disabled={busy || (editing && !editValue.trim())}
                onClick={() => {
                  if (editing) return runAction(saveEdit);
                  setEditValue(content);
                  setEditing(true);
                }} className={`${buttonClass} text-slate-600`}>
                {editing ? t('postSave') : t('commentEdit')}
              </button>
            )}
            {editing && (
              <button type="button" disabled={busy} onClick={() => setEditing(false)} className={buttonClass}>
                {t('cancel')}
              </button>
            )}
            {(owner || currentUser?.role?.toLowerCase() === 'admin') && (
              <button type="button" disabled={busy} onClick={() => runAction(remove)} className={`${buttonClass} text-rose-600`}>
                {t('commentDelete')}
              </button>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => setIsReplying((prev) => !prev)}
              className="rounded-xl bg-uit-100/70 hover:bg-uit-200 px-3 py-1.5 text-xs font-medium text-slate-600 transition-all duration-200 hover:text-forum-primary"
            >
              {t('commentReply')}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setReportError('');
                setIsReportOpen(true);
              }}
              className="rounded-xl bg-uit-100/70 hover:bg-uit-200 px-3 py-1.5 text-xs font-medium text-slate-600 transition-all duration-200 hover:text-rose-600"
            >
              {t('postReport')}
            </button>
          </div>
          {isReplying ? (
            <div className="mt-3 space-y-2">
              <textarea
                value={replyValue}
                onChange={(event) => setReplyValue(event.target.value)}
                placeholder={t('commentReplyPlaceholder')}
                className="min-h-24 w-full rounded-2xl field bg-forum-surface px-4 py-3 text-sm text-slate-700"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={busy || !replyValue.trim()}
                  onClick={async () => {
                    setSubmitting(true);
                    try {
                      await onReply(comment.id, replyValue.trim());
                      pushToast(t('commentReplyPosted'));
                      setReplyValue('');
                      setIsReplying(false);
                    } catch {
                      pushToast(t('commentReplyFailed'));
                    } finally {
                      setSubmitting(false);
                    }
                  }}
                  className="rounded-2xl bg-forum-primary px-4 py-2 text-sm font-semibold text-white transition-all duration-200 hover:bg-forum-secondary"
                >
                  {t('commentReply')}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setReplyValue('');
                    setIsReplying(false);
                  }}
                  className="rounded-2xl bg-uit-100/70 hover:bg-uit-200 px-4 py-2 text-sm font-semibold text-slate-600 transition-all duration-200 hover:text-slate-900"
                >
                  {t('cancel')}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
      <ReportDialog
        targetLabel={t('reportTargetComment')}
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
            await reportComment(postId, comment.id, payload);
            setIsReportOpen(false);
            pushToast(t('reportCommentSent'));
          } catch (error) {
            const detail =
              typeof error === 'object' &&
              error !== null &&
              'response' in error &&
              typeof error.response === 'object' &&
              error.response !== null &&
              'status' in error.response &&
              error.response.status === 409
                ? t('reportCommentDuplicate')
                : t('reportFailed');
            setReportError(detail);
          } finally {
            setIsReporting(false);
          }
        }}
      />
      {replies}
    </div>
  );
}
