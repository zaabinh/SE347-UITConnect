'use client';

import { useState } from 'react';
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
  onReply: (parentId: number, content: string) => Promise<void>;
};

export default function CommentItem({ comment, depth = 0, postId, currentUser, onReply }: CommentItemProps) {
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

  return (
    <div className={`${depth > 0 ? 'ml-5 pl-5' : ''}`}>
      <div className="flex items-start gap-3 rounded-3xl bg-uit-50 p-4">
        <Avatar src={comment.author.avatar} alt={comment.author.name} size={40} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-slate-900">{comment.author.name}</p>
            <p className="text-xs text-slate-500">{comment.author.username}</p>
            <span className="text-xs text-slate-400">/</span>
            <p className="text-xs text-slate-500">{formatRelativeTime(comment.createdAt)}</p>
          </div>
          {editing ? <textarea className="mt-2 min-h-20 w-full rounded-xl field px-3 py-2 text-sm" value={editValue} onChange={(event) => setEditValue(event.target.value)} /> : <p className="mt-2 text-sm leading-6 text-slate-700">{content}</p>}
          <div className="mt-3 flex items-center gap-2">
            <button type="button" onClick={async () => { const next = !liked; const result = next ? await likeComment(postId, comment.id) : await unlikeComment(postId, comment.id); setLiked(next); setLikesCount(result.likes_count); }} className="rounded-xl bg-uit-100/70 px-3 py-1.5 text-xs font-medium text-slate-600">{liked ? 'Unlike' : 'Like'} ({likesCount})</button>
            {currentUser?.id === comment.authorId ? <>
              <button type="button" onClick={async () => { if (editing) { const result = await updateComment(postId, comment.id, editValue.trim()); setContent(result.content); } setEditing((value) => !value); }} className="rounded-xl bg-uit-100/70 px-3 py-1.5 text-xs font-medium text-slate-600">{editing ? 'Save' : 'Edit'}</button>
              <button type="button" onClick={async () => { await deleteComment(postId, comment.id); setContent('[deleted]'); }} className="rounded-xl bg-uit-100/70 px-3 py-1.5 text-xs font-medium text-rose-600">Delete</button>
            </> : null}
            <button
              type="button"
              onClick={() => setIsReplying((prev) => !prev)}
              className="rounded-xl bg-uit-100/70 hover:bg-uit-200 px-3 py-1.5 text-xs font-medium text-slate-600 transition-all duration-200 hover:text-forum-primary"
            >
              {t('commentReply')}
            </button>
            <button
              type="button"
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
                  disabled={submitting || !replyValue.trim()}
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
      {comment.replies.length ? (
        <div className="mt-3 space-y-3">
          {comment.replies.map((reply) => (
            <CommentItem key={reply.id} comment={reply} depth={depth + 1} postId={postId} currentUser={currentUser} onReply={onReply} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
