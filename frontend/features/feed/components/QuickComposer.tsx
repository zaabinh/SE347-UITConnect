'use client';

import { useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { useRouter } from 'next/navigation';
import { FiChevronUp, FiPlusCircle, FiSend } from 'react-icons/fi';
import Avatar from '@/shared/ui/Avatar';
import Button from '@/shared/ui/Button';
import { useToast } from '@/shared/ui/Toast';
import { getStoredUser } from '@/shared/api/axios';
import { createPost } from '@/features/posts/api';
import { FALLBACK_AVATAR } from '@/features/posts/mappers';
import { useI18n } from '@/shared/i18n';

const QUICK_TAG_LIMIT = 5;

export default function QuickComposer({ suggestedTags }: Readonly<{ suggestedTags: string[] }>) {
  const router = useRouter();
  const { pushToast } = useToast();
  const { t } = useI18n();
  const [composerOpen, setComposerOpen] = useState(false);
  const [quickPostTitle, setQuickPostTitle] = useState('');
  const [quickPostContent, setQuickPostContent] = useState('');
  const [quickSelectedTags, setQuickSelectedTags] = useState<string[]>([]);
  const [quickPostSubmitting, setQuickPostSubmitting] = useState(false);
  const promptRef = useRef<HTMLButtonElement>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);
  const user = useMemo(() => getStoredUser(), []);
  const quickSuggestedTags = [...new Set([...quickSelectedTags, ...suggestedTags])].slice(0, QUICK_TAG_LIMIT);

  const handleQuickCreatePost = async () => {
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

      setQuickPostTitle('');
      setQuickPostContent('');
      setQuickSelectedTags([]);
      pushToast(t(created.status === 'pending' ? 'feedPending' : 'feedCreateSuccess'));
      router.replace(`/post/${created.id}`);
    } catch {
      pushToast(t('feedCreateError'));
    } finally {
      setQuickPostSubmitting(false);
    }
  };

  return (
    <section className="dashboard-card overflow-hidden p-4 sm:p-5">
      <div className="flex items-center gap-3">
        <div className="shrink-0">
          <Avatar src={user?.avatar_url || FALLBACK_AVATAR} alt={user?.full_name || t('feedCurrentUser')} size={40} />
        </div>
        {composerOpen ? (
          <input
            type="text"
            value={quickPostTitle}
            onChange={(event) => setQuickPostTitle(event.target.value)}
            placeholder={t('feedQuickTitlePlaceholder')}
            aria-label={t('feedQuickTitlePlaceholder')}
            className="min-w-0 flex-1 rounded-xl field px-3 py-2 text-sm font-medium text-ink-800"
          />
        ) : (
          <button
            type="button"
            ref={promptRef}
            onClick={() => {
              // The form is inert while collapsed, so it must render open before it can take focus.
              flushSync(() => setComposerOpen(true));
              composerRef.current?.focus({ preventScroll: true });
            }}
            className="min-h-11 min-w-0 flex-1 truncate rounded-xl bg-uit-100/70 hover:bg-uit-200 px-3 py-2 text-left text-sm text-ink-500 transition-colors"
          >
            {quickPostTitle.trim() || quickPostContent.trim() || t('feedQuickContentPlaceholder')}
          </button>
        )}
        {composerOpen ? (
          <button
            type="button"
            onClick={() => {
              flushSync(() => setComposerOpen(false));
              promptRef.current?.focus({ preventScroll: true });
            }}
            aria-label={t('feedCollapseComposer')}
            title={t('feedCollapseComposer')}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-ink-600 transition-colors hover:bg-uit-50 hover:text-uit-700"
          >
            <FiChevronUp aria-hidden className="h-5 w-5" />
          </button>
        ) : null}
      </div>
      <div
        inert={!composerOpen}
        className={`grid motion-safe:transition-[grid-template-rows,opacity] motion-safe:duration-300 motion-safe:ease-out ${
          composerOpen ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'
        }`}
      >
        {/* Padding leaves room for the focus ring inside the clipped area. */}
        <div className="-mx-1 min-h-0 overflow-hidden px-1">
          <textarea
            ref={composerRef}
            value={quickPostContent}
            onChange={(event) => setQuickPostContent(event.target.value)}
            placeholder={t('feedQuickContentPlaceholder')}
            aria-label={t('feedQuickContentPlaceholder')}
            rows={2}
            className="mt-3 block min-h-[76px] w-full resize-y rounded-2xl field px-3 py-2.5 text-sm leading-6 text-ink-700"
          />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 pb-1 pt-3">
            {suggestedTags.length > 0 && (
              <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                <span className="mr-1 text-xs font-medium text-ink-500">{t('feedTags')}</span>
                {quickSuggestedTags.map((tag) => {
                  const active = quickSelectedTags.includes(tag);
                  return (
                    <button
                      key={`quick-tag-${tag}`}
                      type="button"
                      aria-pressed={active}
                      onClick={() =>
                        setQuickSelectedTags((prev) =>
                          prev.includes(tag) ? prev.filter((item) => item !== tag) : [...prev, tag]
                        )
                      }
                      className={`max-w-full break-words rounded-full px-2.5 py-1 text-xs font-medium transition-colors ${
                        active
                          ? 'bg-uit-200 text-uit-800'
                          : 'bg-uit-100/70 hover:bg-uit-200 text-ink-500'
                      }`}
                    >
                      #{tag}
                    </button>
                  );
                })}
              </div>
            )}
            <div className="ml-auto flex w-full items-center justify-end gap-2 sm:w-auto">
              <Button className="gap-2" variant="ghost" onClick={() => router.push('/create')}>
                <FiPlusCircle className="h-4 w-4 shrink-0" />
                {t('feedOpenFullComposer')}
              </Button>
              <Button
                className="shrink-0 gap-2"
                onClick={handleQuickCreatePost}
                disabled={!quickPostContent.trim() || quickPostSubmitting}
              >
                <FiSend className="h-4 w-4" />
                {quickPostSubmitting ? t('feedPublishing') : t('feedPublish')}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
