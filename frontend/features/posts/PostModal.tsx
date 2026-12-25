'use client';

import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import Link from 'next/link';
import { FiMaximize2, FiX } from 'react-icons/fi';
import PostDetailView from '@/features/posts/components/PostDetailView';
import { useI18n } from '@/shared/i18n';
import type { Post } from '@/features/posts/types';

type PostModalProps = {
  postId: number;
  onClose: () => void;
  onChange: (post: Post, liked: boolean, bookmarked: boolean) => void;
};

const iconButton = 'flex h-10 w-10 items-center justify-center rounded-2xl bg-forum-surface text-ink-600 shadow-card transition-colors hover:bg-uit-100 hover:text-uit-700';

export default function PostModal({ postId, onClose, onChange }: Readonly<PostModalProps>) {
  const { t } = useI18n();
  const overlayRef = useRef<HTMLDialogElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    // The page behind stays mounted but cannot be focused or clicked.
    const page = document.querySelector('main');
    const opener = document.activeElement as HTMLElement | null;
    page?.setAttribute('inert', '');
    closeRef.current?.focus();
    return () => {
      page?.removeAttribute('inert');
      opener?.focus({ preventScroll: true });
    };
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as Node;
      // The report dialog opens on top of this one; leave its key presses alone.
      const isMine = target === document.body || overlayRef.current?.contains(target);
      if (event.key === 'Escape' && isMine) onClose();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  return createPortal(
    // Not showModal(): its top layer would cover the report dialog and toasts opened from here.
    <dialog
      ref={overlayRef}
      open
      aria-modal="true"
      aria-label={t('postDialog')}
      className="fixed inset-0 z-[70] m-0 h-full max-h-none w-full max-w-none overflow-y-auto overscroll-contain bg-transparent px-3 py-4 text-inherit motion-safe:animate-fade-in sm:py-8"
    >
      {/* Pointer shortcut only; keyboard users have Escape and the close button. */}
      <button type="button" tabIndex={-1} aria-hidden onClick={onClose} className="fixed inset-0 cursor-default bg-slate-950/50 backdrop-blur-sm" />
      <div className="relative mx-auto max-w-[760px] motion-safe:animate-rise">
        <div className="sticky top-0 z-10 mb-3 flex justify-end gap-2">
          <Link href={`/post/${postId}`} aria-label={t('postOpenFull')} title={t('postOpenFull')} className={iconButton}>
            <FiMaximize2 aria-hidden className="h-4 w-4" />
          </Link>
          <button ref={closeRef} type="button" onClick={onClose} aria-label={t('postDialogClose')} title={t('postDialogClose')} className={iconButton}>
            <FiX aria-hidden className="h-5 w-5" />
          </button>
        </div>
        <PostDetailView postId={postId} inModal onChange={onChange} />
      </div>
    </dialog>,
    document.body
  );
}
