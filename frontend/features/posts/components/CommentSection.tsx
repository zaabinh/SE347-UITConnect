'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import CommentItem from '@/features/posts/components/CommentItem';
import { useToast } from '@/shared/ui/Toast';
import { createComment, getComments } from '@/features/posts/api';
import { mapAuthor } from '@/features/posts/mappers';
import type { ApiComment, CommentNode } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';
import { useI18n } from '@/shared/i18n';
import { useRealtime } from '@/shared/realtime/useRealtime';

type CommentSectionProps = {
  postId: number;
  currentUser: UserProfile | null;
  onCountChange: (count: number) => void;
};

function countNodes(nodes: CommentNode[]): number {
  return nodes.reduce((count, node) => count + Number(node.status === 'active') + countNodes(node.replies), 0);
}

function mapCommentNode(comment: ApiComment): CommentNode {
  return {
    id: comment.id,
    status: comment.status,
    postId: comment.post_id,
    parentId: comment.parent_id,
    authorId: comment.user_id,
    content: comment.content,
    createdAt: comment.created_at,
    author: mapAuthor(comment.author),
    replies: (comment.replies || []).map(mapCommentNode),
    likesCount: comment.likes_count || 0,
    isLiked: comment.is_liked || false,
  };
}

export default function CommentSection({ postId, currentUser, onCountChange }: Readonly<CommentSectionProps>) {
  const { t } = useI18n();
  const { pushToast } = useToast();
  const [value, setValue] = useState('');
  const [comments, setComments] = useState<CommentNode[]>([]);
  const [loading, setLoading] = useState(true);

  const [loadFailed, setLoadFailed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const requestId = useRef<symbol | null>(null);

  const loadComments = useCallback(async () => {
    const id = Symbol();
    requestId.current = id;
    setLoading(true);
    setLoadFailed(false);
    try {
      const data = await getComments(postId);
      if (id !== requestId.current) return;
      const nodes = data.map(mapCommentNode);
      setComments(nodes);
      onCountChange(countNodes(nodes));
    } catch {
      if (id === requestId.current) setLoadFailed(true);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [postId, onCountChange]);

  useEffect(() => {
    void loadComments();
    return () => { requestId.current = null; };
  }, [loadComments]);

  useRealtime(`post:${postId}`, {
    delay: 1000,
    jitter: 1000,
    onEvent: ({ type }) => !['comment.created', 'comment.updated', 'comment.removed', 'sync'].includes(type),
    // No loading state here: unmounting the list would discard replies being written.
    refresh: async () => {
      const id = requestId.current;
      const nodes = (await getComments(postId)).map(mapCommentNode);
      if (id !== requestId.current) return;
      setComments(nodes);
      setLoadFailed(false);
      onCountChange(countNodes(nodes));
    },
  });

  const totalComments = useMemo(() => countNodes(comments), [comments]);

  const handleReply = useCallback(
    async (parentId: number, content: string) => {
      await createComment(postId, { content, parent_id: parentId });
      await loadComments();
    },
    [loadComments, postId]
  );

  return (
    <section className="card-surface rounded-3xl p-6">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-xl font-semibold text-slate-900">{t('postComments')}</h3>
        {!loading && !loadFailed && <span className="rounded-full bg-uit-100/70 px-3 py-1 text-xs font-medium text-slate-500">{totalComments} {t('postComments')}</span>}
      </div>

      <div className="mt-5 rounded-3xl bg-uit-50 p-4">
        <textarea
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={t('commentPlaceholder')}
          className="min-h-28 w-full rounded-2xl field bg-forum-surface px-4 py-3 text-sm text-slate-700"
        />
        <div className="mt-3 flex justify-end">
          <button
            type="button"
            disabled={!value.trim() || submitting}
            onClick={async () => {
              setSubmitting(true);
              try {
                await createComment(postId, { content: value.trim() });
                pushToast(t('commentPosted'));
                setValue('');
                await loadComments();
              } catch {
                pushToast(t('commentFailed'));
              } finally {
                setSubmitting(false);
              }
            }}
            className="rounded-2xl bg-forum-primary px-4 py-2 text-sm font-semibold text-white transition-all duration-200 hover:bg-forum-secondary"
          >
            {t('commentPost')}
          </button>
        </div>
      </div>

      <div className="mt-5 space-y-4">
        {loading && <output className="text-sm text-slate-500">{t('commentsLoading')}</output>}
        {!loading && loadFailed && (
          <p role="alert">{t('commentsError')} <button type="button" className="underline" onClick={loadComments}>{t('retry')}</button></p>
        )}
        {!loading && !loadFailed && comments.length === 0 && (
          <p className="text-sm text-slate-500">{t('commentsEmpty')}</p>
        )}
        {!loading && !loadFailed && comments.map((comment) => (
          <CommentItem key={comment.id} comment={comment} postId={postId} currentUser={currentUser} onReply={handleReply} onDeleted={loadComments} />
        ))}
      </div>
    </section>
  );
}
