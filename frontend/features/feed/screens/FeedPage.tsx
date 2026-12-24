'use client';

import { useSearchParams } from 'next/navigation';
import PageLoading from '@/shared/ui/PageLoading';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import PostList from '@/features/feed/components/PostList';
import { useI18n } from '@/shared/i18n';
import LoadError from '@/shared/ui/LoadError';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';
import { Suspense, useCallback, useState } from 'react';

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
  const [searchQuery, setSearchQuery] = useState(searchParams.get('q') ?? '');
  const debouncedSearch = useDebouncedValue(searchQuery, 350);
  const handleCloseMobileSidebar = useCallback(() => setIsMobileSidebarOpen(false), [setIsMobileSidebarOpen]);
  const handleToggleSidebarCollapse = useCallback(() => setIsSidebarCollapsed((prev) => !prev), [setIsSidebarCollapsed]);
  const handleOpenMobileSidebar = useCallback(() => setIsMobileSidebarOpen(true), [setIsMobileSidebarOpen]);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth) {
    return <PageLoading label={t('feedCheckingSession')} />;
  }

  const sidebarOffsetClass = isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60';
  const tab = searchParams.get('tab');
  const initialFeedMode = tab === 'following' || tab === 'trending' ? tab : 'for-you';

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
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
      />
      <div className={`h-[calc(100dvh-5.25rem)] min-h-0 px-0 pt-0 pb-0 transition-[margin] duration-300 ease-in-out ${sidebarOffsetClass}`}>
        <section className="scroll-panel h-full w-full min-w-0 overflow-y-auto px-3 pt-6 pb-6">
          <PostList searchQuery={debouncedSearch} initialFeedMode={initialFeedMode} openPostId={Number(searchParams.get('post')) || null} />
        </section>
      </div>
    </main>
  );
}
