'use client';

import { useParams } from 'next/navigation';
import { useState } from 'react';
import PageLoading from '@/shared/ui/PageLoading';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import PostDetailView from '@/features/posts/components/PostDetailView';
import { useI18n } from '@/shared/i18n';
import LoadError from '@/shared/ui/LoadError';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';

export default function PostDetailPage() {
  const params = useParams<{ id: string }>();
  const { t } = useI18n();
  const { isCheckingAuth, userEmail, sessionError } = useAuthGuard();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const [searchQuery, setSearchQuery] = useState('');

  if (sessionError) return <LoadError />;
  if (isCheckingAuth) return <PageLoading label={t('postLoading')} />;

  return (
    <main className="min-h-screen bg-slate-100">
      <Sidebar
        isCollapsed={isSidebarCollapsed}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
        onToggleCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
      />
      <Topbar
        isSidebarCollapsed={isSidebarCollapsed}
        onOpenMobileSidebar={() => setIsMobileSidebarOpen(true)}
        userEmail={userEmail}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
      />
      <div className={`px-4 py-6 transition-[margin] duration-300 ease-in-out ${isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60'}`}>
        <PostDetailView postId={Number(params.id)} />
      </div>
    </main>
  );
}
