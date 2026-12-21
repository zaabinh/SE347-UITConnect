'use client';

import { useParams, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import Button from '@/shared/ui/Button';
import { useToast } from '@/shared/ui/Toast';
import { getPost, sharePostWithEdit } from '@/features/posts/api';
import LoadError from '@/shared/ui/LoadError';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';
import { useI18n } from '@/shared/i18n';

export default function SharePostPage() {
  const { t } = useI18n();
  const params = useParams<{ id: string }>();
  const postId = Number(params.id);
  const router = useRouter();
  const { pushToast } = useToast();
  const { isCheckingAuth, userEmail, sessionError } = useAuthGuard();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [caption, setCaption] = useState('');
  const [original, setOriginal] = useState<{ title: string; content: string; author: string } | null>(null);

  useEffect(() => {
    if (!Number.isFinite(postId)) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setOriginal(null);
    let mounted = true;
    void (async () => {
      try {
        const post = await getPost(postId);
        if (!mounted) return;
        setOriginal({
          title: post.title,
          content: post.content,
          author: post.author.username || post.author.id,
        });
      } catch {
        if (mounted) setOriginal(null);
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [postId]);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth || loading) {
    return <main className="flex min-h-screen items-center justify-center bg-slate-100">{t('loading')}</main>;
  }
  if (!original) return <LoadError message={t('shareLoadFailed')} />;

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
        <div className="mx-auto max-w-3xl space-y-4">
          <h1 className="text-3xl font-bold text-slate-900">{t('shareTitle')}</h1>
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card">
            <label htmlFor="share-caption" className="mb-2 block text-sm font-semibold text-slate-700">{t('shareCaptionLabel')}</label>
            <textarea
              id="share-caption"
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              className="min-h-28 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none focus:border-forum-primary"
              placeholder={t('shareCaptionPlaceholder')}
            />
          </section>
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('shareOriginal')}</p>
            <h2 className="mt-2 text-xl font-bold text-slate-900">{original.title}</h2>
            <p className="mt-1 text-sm text-slate-500">From @{original.author}</p>
            <p className="mt-3 whitespace-pre-line text-sm text-slate-700">{original.content}</p>
          </section>
          <div className="flex justify-end gap-3">
            <Button type="button" variant="outline" onClick={() => router.back()}>
              {t('cancel')}
            </Button>
            <Button
              type="button"
              onClick={async () => {
                try {
                  const result = await sharePostWithEdit(postId, { caption });
                  pushToast(t('shareSubmitted'));
                  router.push(`/post/${result.post_id}`);
                } catch {
                  pushToast(t('shareFailed'));
                }
              }}
            >
              {t('shareNow')}
            </Button>
          </div>
        </div>
      </div>
    </main>
  );
}
