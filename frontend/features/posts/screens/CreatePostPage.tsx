'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';
import PageLoading from '@/shared/ui/PageLoading';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import PostEditor from '@/features/posts/components/PostEditor';
import { useToast } from '@/shared/ui/Toast';
import { createPost } from '@/features/posts/api';
import LoadError from '@/shared/ui/LoadError';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';
import { useI18n } from '@/shared/i18n';

export default function CreatePostPage() {
  const { t } = useI18n();
  const router = useRouter();

  const { pushToast } = useToast();
  const { isCheckingAuth, userId, userEmail, sessionError } = useAuthGuard();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const [searchQuery, setSearchQuery] = useState('');

  if (sessionError) return <LoadError />;
  if (isCheckingAuth) {
    return <PageLoading label={t('editorLoading')} />;
  }

  const sidebarOffsetClass = isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60';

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
      <div className={`px-4 py-6 transition-[margin] duration-300 ease-in-out ${sidebarOffsetClass}`}>
        <div className="mx-auto max-w-[1500px] space-y-5">
          <div>
            <h1 className="text-3xl font-bold text-slate-900">{t('createTitle')}</h1>
            <p className="mt-2 text-sm text-slate-600">{t('createDesc')}</p>
          </div>
          <PostEditor
            key={userId}
            userId={userId}
            mode="create"
            draftKey="create"
            onSubmit={async (draft) => {
              try {
                const newPost = await createPost({
                  title: draft.title,
                  content: draft.content,
                  cover_media_id: draft.coverMediaId,
                  tags: draft.tags,
                });
                pushToast(newPost.status === 'pending' ? t('createPending') : t('createPublished'));
                router.push(`/post/${newPost.id}`);
                return true;
              } catch {
                pushToast(t('createFailed'));
                return false;
              }
            }}
          />
        </div>
      </div>
    </main>
  );
}
