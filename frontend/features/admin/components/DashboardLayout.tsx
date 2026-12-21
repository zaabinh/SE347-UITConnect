'use client';

import LoadError from '@/shared/ui/LoadError';
import PageLoading from '@/shared/ui/PageLoading';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';
import { Suspense, useState } from 'react';
import { useI18n } from '@/shared/i18n';

export default function DashboardLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const { t } = useI18n();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const { userEmail, isCheckingAuth, sessionError, isAdmin } = useAuthGuard();
  const [searchQuery, setSearchQuery] = useState('');

  const toggleSidebarCollapse = () => setIsSidebarCollapsed(!isSidebarCollapsed);
  const toggleMobileSidebar = () => setIsMobileSidebarOpen(!isMobileSidebarOpen);
  const closeMobileSidebar = () => setIsMobileSidebarOpen(false);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth) return <PageLoading label={t('adminLoading')} />;

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 via-blue-50/30 to-slate-100">
      <Suspense fallback={null}>
        <Sidebar
          isCollapsed={isSidebarCollapsed}
          isMobileOpen={isMobileSidebarOpen}
          onToggleCollapse={toggleSidebarCollapse}
          onCloseMobile={closeMobileSidebar}
        />
      </Suspense>

      <Topbar
        isSidebarCollapsed={isSidebarCollapsed}
        onOpenMobileSidebar={toggleMobileSidebar}
        userEmail={userEmail}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
      />
      <div className={`transition-[margin] duration-300 ease-in-out ${isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60'}`}>
        <main className="p-8 space-y-8">
          {isAdmin ? children : <p role="alert">{t('adminAccessRequired')}</p>}
        </main>
      </div>
    </div>
  );
}
