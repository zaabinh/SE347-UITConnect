'use client';

import { useEffect, useState } from 'react';
import { getTrendingTags, type TrendingTag } from '@/features/feed/api';
import Skeleton from '@/shared/ui/Skeleton';
import { useI18n } from '@/shared/i18n';

type TrendingTagsProps = {
  activeTag: string | null;
  onSelectTag: (tag: string) => void;
};

export default function TrendingTags({ activeTag, onSelectTag }: TrendingTagsProps) {
  const { t } = useI18n();
  const [tags, setTags] = useState<TrendingTag[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setFailed(false);
    getTrendingTags()
      .then((items) => { if (active) setTags(items); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [retry]);

  return (
    <aside aria-labelledby="trending-tags-title" className="sticky top-0 hidden w-64 shrink-0 rounded-[28px] shadow-card bg-forum-surface p-5 xl:block">
      <h2 id="trending-tags-title" className="text-sm font-semibold text-ink-900">{t('feedTrendingTags')}</h2>
      <p className="text-xs text-ink-500">{t('feedTrendingPeriod')}</p>
      {failed ? (
        <p role="alert" className="mt-4 text-sm text-rose-600">
          {t('tagsError')}{' '}
          <button type="button" className="underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button>
        </p>
      ) : !tags ? (
        <div className="mt-4 space-y-3">
          {[1, 2, 3, 4].map((row) => <Skeleton key={row} className="h-8 w-full" />)}
        </div>
      ) : !tags.length ? (
        <p className="mt-4 text-sm text-ink-600">{t('feedTrendingEmpty')}</p>
      ) : (
        <ol className="-mx-2 mt-3 space-y-1">
          {tags.map(({ tag_name: name, post_count: count }) => (
            <li key={name}>
              <button
                type="button"
                aria-pressed={name === activeTag}
                onClick={() => onSelectTag(name)}
                className={`flex w-full items-center justify-between gap-3 rounded-xl px-2 py-2 text-left text-sm transition-colors hover:bg-uit-50 hover:text-uit-700 ${
                  name === activeTag ? 'bg-uit-100 text-uit-800' : 'text-ink-700'
                }`}
              >
                <span className="min-w-0 truncate font-medium">#{name}</span>
                <span className="shrink-0 text-xs text-ink-500">{count} {t(count === 1 ? 'feedTrendingPost' : 'feedTrendingPosts')}</span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </aside>
  );
}
