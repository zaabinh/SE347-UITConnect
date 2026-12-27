'use client';

import { useParams, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import PageLoading from '@/shared/ui/PageLoading';
import Sidebar from '@/features/navigation/Sidebar';
import Topbar from '@/features/navigation/Topbar';
import PostEditor from '@/features/posts/components/PostEditor';
import Modal from '@/shared/ui/Modal';
import { useToast } from '@/shared/ui/Toast';
import { fetchCurrentUser } from '@/features/auth/api';
import { deletePost, getPost, updatePost } from '@/features/posts/api';
import type { EditorPostDraft } from '@/features/posts/types';
import LoadError from '@/shared/ui/LoadError';
import { useAuthGuard } from '@/features/auth/useAuthGuard';
import { useResponsiveSidebar } from '@/features/navigation/useResponsiveSidebar';
import { useI18n } from '@/shared/i18n';

export default function EditPostPage() {
  const { t } = useI18n();
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const { pushToast } = useToast();
  const { isCheckingAuth, userEmail, sessionError } = useAuthGuard();
  const { isSidebarCollapsed, isMobileSidebarOpen, setIsSidebarCollapsed, setIsMobileSidebarOpen } = useResponsiveSidebar();
  const [searchQuery, setSearchQuery] = useState('');
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [post, setPost] = useState<EditorPostDraft | null>(null);
  const [postId, setPostId] = useState<number | null>(null);
  const [isShare, setIsShare] = useState(false);

  useEffect(() => {
    let isMounted = true;

    const loadEditor = async () => {
      setLoading(true);
      setPost(null);
      try {
        const id = Number(params.id);
        const [postData, currentUser] = await Promise.all([getPost(id), fetchCurrentUser()]);

        if (!isMounted) {
          return;
        }

        if (postData.user_id !== currentUser.id) {
          router.replace('/feed');
          return;
        }

        setPostId(postData.id);
        setIsShare(postData.original_post_id != null);
        setPost({
          title: postData.title,
          content: postData.content,
          tags: [...postData.tags, ...(postData.requested_new_tags ?? [])],
          image: postData.cover_image || '',
          coverMediaId: postData.cover_media_id,
        });
      } catch {
        if (isMounted) setPost(null);
      } finally {
        if (isMounted) {
          setLoading(false);
        }
      }
    };

    void loadEditor();
    return () => {
      isMounted = false;
    };
  }, [params.id, router]);

  if (sessionError) return <LoadError />;
  if (isCheckingAuth || loading) {
    return <PageLoading label={t('editorLoading')} />;
  }

  const sidebarOffsetClass = isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60';

  if (!post || postId === null) {
    return <LoadError message={t('editorLoadFailed')} />;
  }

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
            <h1 className="text-3xl font-bold text-slate-900">{t('editTitle')}</h1>
            <p className="mt-2 text-sm text-slate-600">{t('editDesc')}</p>
          </div>
          <PostEditor
            mode="edit"
            postId={postId}
            isShare={isShare}
            initialValue={post}
            onSubmit={async (draft) => {
              try {
                await updatePost(postId, {
                  title: draft.title,
                  content: draft.content,
                  cover_media_id: draft.coverMediaId === post.coverMediaId && draft.image === post.image
                    ? undefined : draft.coverMediaId ?? null,
                  tags: draft.tags,
                });
                pushToast(t('editUpdated'));
                router.push(`/post/${postId}`);
              } catch {
                pushToast(t('editFailed'));
              }
            }}
            onDelete={() => setIsDeleteOpen(true)}
          />
        </div>
      </div>
      <Modal
        open={isDeleteOpen}
        title={t('deleteConfirmTitle')}
        description={t('deleteConfirmDesc')}
        confirmLabel={t('editorDeletePost')}
        onCancel={() => setIsDeleteOpen(false)}
        onConfirm={async () => {
          try {
            await deletePost(postId);
            pushToast(t('deleted'));
            router.push('/feed');
          } catch {
            pushToast(t('deleteFailed'));
          }
        }}
      />
    </main>
  );
}
