'use client';

import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import PageLoading from '@/shared/ui/PageLoading';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import FeedSort from '@/features/feed/components/FeedSort';
import PostList from '@/features/feed/components/PostList';
import { useI18n } from '@/shared/i18n';
import LoadError from '@/shared/ui/LoadError';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { feedUrl, resolveFeedSearch } from '@/features/feed/filters';
import { tagForName, tagHref, useTagCatalog } from '@/features/tags/useTagCatalog';
import type { SortOption } from '@/features/feed/types';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';
import { Suspense, useCallback, useEffect, useRef, useState } from 'react';

export default function FeedPage() {
  const { t } = useI18n();
  return (
    <Suspense fallback={<PageLoading label={t('feedLoading')} />}>
      <FeedPageContent />
    </Suspense>
  );
}

function FeedPageContent() {
  const { isCheckingAuth, userEmail, sessionError } = useAuthGuard();
  const { t } = useI18n();
  const searchParams = useSearchParams();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const router = useRouter();
  const { slug } = useParams<{ slug?: string }>();
  const tagPage = slug !== undefined;
  const catalog = useTagCatalog(!isCheckingAuth && !sessionError);
  const query = searchParams.toString();
  const raw = tagPage ? '' : searchParams.get('q') ?? '';
  const requestedTag = slug ?? searchParams.get('tag');
  const { search, tag, error: searchError } = resolveFeedSearch(raw, requestedTag, catalog.tags);
  const error = !tagPage && searchParams.getAll('tag').length > 1 ? 'feedMultipleTags' : searchError;
  const blocked = !!error || (!!tag && (catalog.loading || catalog.failed));
  const panel = useRef<HTMLElement>(null);
  const [draft, setDraft] = useState<{ value: string; composing: boolean; origin: string } | null>(null);
  const [sortBy, setSortBy] = useState<SortOption>('latest');
  const changeSearch = useCallback((value: string, composing = false) => {
    setDraft({ value, composing, origin: window.location.href });
  }, []);

  useEffect(() => {
    // A URL update can render after the next keystroke. Keep input started on that URL.
    const current = window.location.href;
    setDraft((pending) => pending?.origin === current ? pending : null);
  }, [query, slug]);

  useEffect(() => {
    if (tagPage || !draft || draft.composing) return;
    const timer = window.setTimeout(() => {
      if (window.location.href !== draft.origin) return;
      const next = resolveFeedSearch(draft.value, null, catalog.tags);
      const target = feedUrl(query, next.tag ? { tag: next.tag.slug, q: next.search } : { q: draft.value });
      // Same-page edits update useSearchParams without a delayed router transition.
      if (target === feedUrl(query, {})) setDraft(null);
      else window.history.replaceState(null, '', target + window.location.hash);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [catalog.tags, draft, query, tagPage]);

  // Normalize direct links and searches submitted from other screens.
  useEffect(() => {
    if (!draft && !error && !tagPage && tag && (tag.slug !== requestedTag || raw.trim() !== search)) {
      const target = feedUrl(query, { tag: tag.slug, q: search });
      window.history.replaceState(null, '', target + window.location.hash);
    }
  }, [draft, error, query, raw, requestedTag, search, tag, tagPage]);

  // Opening or closing the post popup only changes ?post, so the feed keeps its place.
  const filters = new URLSearchParams(query);
  filters.delete('post');
  const scrollKey = filters.toString();
  useEffect(() => { panel.current?.scrollTo(0, 0); }, [scrollKey, slug]);

  const handleCloseMobileSidebar = useCallback(() => setIsMobileSidebarOpen(false), [setIsMobileSidebarOpen]);
  const handleToggleSidebarCollapse = useCallback(() => setIsSidebarCollapsed((prev) => !prev), [setIsSidebarCollapsed]);
  const handleOpenMobileSidebar = useCallback(() => setIsMobileSidebarOpen(true), [setIsMobileSidebarOpen]);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth) {
    return <PageLoading label={t('feedCheckingSession')} />;
  }

  const sidebarOffsetClass = isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60';
  const tab = tagPage ? null : searchParams.get('tab');
  const invalidSearch = error && /(?:^|\s)#/.test(raw);
  const clearTag = () => router.push(feedUrl(query, { tag: null }), { scroll: false });
  const selectTag = (name: string) => {
    const selected = tagForName(catalog.tags, name);
    if (!selected) return;
    if (!tagPage && selected.id === tag?.id) {
      clearTag();
      return;
    }
    const target = tagPage ? tagHref(selected.slug) : feedUrl(query, {
      tag: selected.slug,
      ...(invalidSearch ? { q: '' } : {}),
    });
    router.push(target, { scroll: false });
  };

  return (
    <main className="min-h-screen overflow-hidden">
      <Sidebar
        isCollapsed={isSidebarCollapsed}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={handleCloseMobileSidebar}
        onToggleCollapse={handleToggleSidebarCollapse}
      />
      <Topbar
        isSidebarCollapsed={isSidebarCollapsed}
        onOpenMobileSidebar={handleOpenMobileSidebar}
        userEmail={userEmail}
        searchQuery={draft?.value ?? raw}
        onSearchChange={changeSearch}
        searchAction={<FeedSort value={sortBy} onChange={setSortBy} />}
      />
      <div className={`h-[calc(100dvh-5.25rem)] min-h-0 px-0 pt-0 pb-0 transition-[margin] duration-300 ease-in-out ${sidebarOffsetClass}`}>
        <section ref={panel} className="scroll-panel h-full w-full min-w-0 overflow-y-auto px-3 pt-6 pb-6">
          {tagPage && (
            <div className="card-surface mb-5 flex flex-wrap items-center justify-between gap-4 p-5">
              <div className="min-w-0">
                <Link className="text-sm font-semibold text-uit-700 hover:underline" href="/feed">{t('postBackToFeed')}</Link>
                {tag && <h1 className="mt-2 break-words text-2xl font-bold text-ink-900">#{tag.name}</h1>}
              </div>
              {tag && (
                <Link className="rounded-full bg-uit-600 px-4 py-2 text-sm font-semibold text-white hover:bg-uit-700"
                  href={feedUrl('', { tag: tag.slug })}>{t('feedOpenTag')}</Link>
              )}
            </div>
          )}
          {catalog.loading && <output className="mb-4 block">{t('tagsLoading')}</output>}
          {catalog.failed && (
            <p role="alert" className="card-surface mb-5 p-4 text-rose-600">
              {t('tagsError')} <button type="button" className="underline" onClick={catalog.retry}>{t('retry')}</button>
            </p>
          )}
          {!catalog.loading && !catalog.failed && error && (
            <div role="alert" className="card-surface mb-5 p-5 text-ink-800">
              <h1 className="font-semibold">{t(error)}</h1>
              {!tagPage && <Link className="mt-2 inline-block text-uit-700 underline" href={feedUrl(query, invalidSearch ? { q: '' } : { tag: null })}>{t('feedFilterClear')}</Link>}
            </div>
          )}
          {!catalog.loading && !catalog.failed && !error && !catalog.tags.length && <p>{t('tagsEmpty')}</p>}
          <PostList
            catalog={catalog.tags}
            tagPage={tagPage}
            blocked={blocked}
            activeTag={tag}
            searchQuery={search ?? ''}
            sortBy={sortBy}
            feedMode={tab === 'following' || tab === 'trending' ? tab : 'for-you'}
            onSelectTag={selectTag}
            onClearTag={clearTag}
            openPostId={Number(searchParams.get('post')) || null}
          />
        </section>
      </div>
    </main>
  );
}
