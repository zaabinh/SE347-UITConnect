'use client';

import { useEffect, useState } from 'react';
import { getTrendingTags, type TrendingTag } from '@/features/feed/api';
import FeedFilter from '@/features/feed/components/FeedFilter';
import Skeleton from '@/shared/ui/Skeleton';
import Tag from '@/shared/ui/Tag';
import { useI18n } from '@/shared/i18n';

type TagsPanelProps = {
  catalog: string[];
  favorites: string[];
  /** Tags of the loaded posts, repeated once per post. */
  postTags: string[];
  showFilter: boolean;
  activeTag: string | null;
  onSelectTag: (tag: string) => void;
  onClear: () => void;
};

const SECTION_LIMIT = 5;

export function suggestTags(postTags: string[], catalog: string[], listed: string[]) {
  const counts = new Map<string, number>();
  for (const tag of postTags) {
    if (catalog.includes(tag) && !listed.includes(tag)) counts.set(tag, (counts.get(tag) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1]).slice(0, SECTION_LIMIT).map(([tag]) => tag);
}

export default function TagsPanel({ catalog, favorites, postTags, showFilter, activeTag, onSelectTag, onClear }: Readonly<TagsPanelProps>) {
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

  const trending = tags?.slice(0, SECTION_LIMIT);
  // Wait for trending so a suggestion does not jump to another section.
  const suggested = tags || failed
    ? suggestTags(postTags, catalog, [...favorites, ...(trending ?? []).map((tag) => tag.tag_name)])
    : [];
  const chips = (names: string[]) => (
    <div className="mt-3 flex flex-wrap gap-2">
      {names.map((name) => <Tag key={name} label={name} active={name === activeTag} onClick={() => onSelectTag(name)} />)}
    </div>
  );

  return (
    <aside aria-labelledby="tags-title" className="sticky top-0 hidden max-h-[calc(100dvh-8.5rem)] w-72 shrink-0 flex-col overflow-hidden rounded-[28px] shadow-card bg-forum-surface xl:flex">
      <h2 id="tags-title" className="shrink-0 px-5 pb-2 pt-5 text-lg font-semibold tracking-tight text-ink-900">{t('feedTags')}</h2>
      <div className="scroll-panel min-h-0 overflow-y-auto px-5 pb-5">
        <h3 className="mt-5 text-sm font-semibold text-ink-900">{t('feedTrendingTags')}</h3>
        <p className="text-xs text-ink-500">{t('feedTrendingPeriod')}</p>
        {failed && (
          <p role="alert" className="mt-4 text-sm text-rose-600">
            {t('tagsError')}{' '}
            <button type="button" className="underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button>
          </p>
        )}
        {!failed && !trending && (
          <div className="mt-4 space-y-3">
            {[1, 2, 3, 4].map((row) => <Skeleton key={row} className="h-8 w-full" />)}
          </div>
        )}
        {!failed && trending?.length === 0 && <p className="mt-4 text-sm text-ink-600">{t('feedTrendingEmpty')}</p>}
        {!failed && trending && trending.length > 0 && (
          <ol className="-mx-2 mt-3 space-y-1">
            {trending.map(({ tag_name: name, post_count: count }) => (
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
        <h3 className="mt-5 text-sm font-semibold text-ink-900">{t('feedFavoriteTags')}</h3>
        {favorites.length ? chips(favorites) : <p className="mt-1 text-xs text-ink-500">{t('feedFavoriteEmpty')}</p>}
        {suggested.length > 0 && (
          <>
            <h3 className="mt-5 text-sm font-semibold text-ink-900">{t('feedSuggestedTags')}</h3>
            {chips(suggested)}
          </>
        )}
        {showFilter && (catalog.length > 0 || activeTag) ? (
          <div className="-mx-2 mt-4">
            <FeedFilter tags={catalog} quickCount={0} activeTag={activeTag} onSelectTag={onSelectTag} onClear={onClear} />
          </div>
        ) : null}
      </div>
    </aside>
  );
}
