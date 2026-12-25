'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { FiChevronDown, FiSearch } from 'react-icons/fi';
import Tag from '@/shared/ui/Tag';
import { useI18n } from '@/shared/i18n';

type FeedFilterProps = {
  tags: string[];
  quickCount?: number;
  activeTag: string | null;
  onSelectTag: (tag: string) => void;
  onClear: () => void;
};

export default function FeedFilter({ tags, quickCount = 5, activeTag, onSelectTag, onClear }: Readonly<FeedFilterProps>) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const toggleRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const quick = tags.slice(0, quickCount);
  // A tag picked from the full list or a card stays visible once the list is closed.
  if (activeTag && !quick.includes(activeTag)) quick.unshift(activeTag);
  const search = query.trim().replace(/^#/, '').toLowerCase();
  const matches = tags.filter((tag) => tag.toLowerCase().includes(search)).sort((a, b) => a.localeCompare(b));

  const close = useCallback(() => {
    setOpen(false);
    setQuery('');
    toggleRef.current?.focus();
  }, []);

  useEffect(() => {
    const panel = panelRef.current;
    if (!open || !panel) return;
    inputRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') close(); };
    panel.addEventListener('keydown', onKeyDown);
    return () => panel.removeEventListener('keydown', onKeyDown);
  }, [close, open]);

  return (
    <fieldset aria-label={t('feedFilterTitle')} className="min-w-0">
      <div className="flex flex-wrap items-center gap-2">
        {quick.map((tag) => (
          <Tag key={tag} label={tag} active={tag === activeTag} onClick={() => onSelectTag(tag)} />
        ))}
        {tags.length > quickCount ? (
          <button
            ref={toggleRef}
            type="button"
            aria-expanded={open}
            onClick={() => (open ? close() : setOpen(true))}
            className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold text-uit-700 transition-colors hover:bg-uit-100"
          >
            {t('feedAllTags')} ({tags.length})
            <FiChevronDown aria-hidden className={`h-3.5 w-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />
          </button>
        ) : null}
        {activeTag ? (
          <button type="button" onClick={onClear} className="rounded-full px-3 py-1 text-xs font-semibold text-ink-600 hover:bg-uit-100">
            {t('feedFilterClear')}
          </button>
        ) : null}
      </div>
      {open ? (
        <div ref={panelRef} className="mt-3 rounded-3xl bg-forum-surface p-4 shadow-card">
          <label className="relative block">
            <FiSearch aria-hidden className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-500" />
            <input
              type="search"
              ref={inputRef}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('feedSearchTags')}
              aria-label={t('feedSearchTags')}
              className="field w-full rounded-xl py-2.5 pl-9 pr-3 text-sm text-ink-700"
            />
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            {matches.map((tag) => (
              <Tag key={tag} label={tag} active={tag === activeTag} onClick={() => { onSelectTag(tag); close(); }} />
            ))}
          </div>
          {!matches.length ? <output className="block text-sm text-ink-600">{t('feedNoTagMatch')}</output> : null}
        </div>
      ) : null}
    </fieldset>
  );
}
