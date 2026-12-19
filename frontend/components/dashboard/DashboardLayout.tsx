'use client';

import LoadError from '@/components/ui/LoadError';
import { useAuthGuard } from '@/lib/useAuthGuard';
import Sidebar from '../layout/Sidebar';
import Topbar from '../layout/Topbar';
import { useResponsiveSidebar } from '@/lib/useResponsiveSidebar';
import { Suspense, useState } from 'react';

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const { userEmail, isCheckingAuth, sessionError, isAdmin } = useAuthGuard();
  const [searchQuery, setSearchQuery] = useState('');

  const toggleSidebarCollapse = () => setIsSidebarCollapsed(!isSidebarCollapsed);
  const toggleMobileSidebar = () => setIsMobileSidebarOpen(!isMobileSidebarOpen);
  const closeMobileSidebar = () => setIsMobileSidebarOpen(false);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth) return <main className="p-8">Loading...</main>;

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
      
      <div className={`transition-all duration-200 ${isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60'}`}>
        <Topbar 
          isSidebarCollapsed={isSidebarCollapsed}
          onOpenMobileSidebar={toggleMobileSidebar}
          userEmail={userEmail}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
        />
        
        <main className="p-8 space-y-8">
          {isAdmin ? children : <p role="alert">Administrator access is required.</p>}
        </main>
      </div>
    </div>
  );
}
