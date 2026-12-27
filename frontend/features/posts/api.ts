'use client';

import { api } from '@/shared/api/axios';
import type { ApiComment, ApiPost } from '@/features/posts/types';

export async function getPost(postId: number) {
  const response = await api.get<ApiPost>(`/posts/${postId}`);
  return response.data;
}

export async function createPost(payload: {
  title: string;
  content: string;
  cover_image?: string;
  cover_media_id?: string | null;
  tags: string[];
}) {
  const response = await api.post<ApiPost>('/posts', payload);
  return response.data;
}

export async function updatePost(
  postId: number,
  payload: Partial<{
    title: string;
    content: string;
    cover_image: string | null;
    cover_media_id: string | null;
    tags: string[];
  }>
) {
  const response = await api.patch<ApiPost>(`/posts/${postId}`, payload);
  return response.data;
}

export async function deletePost(postId: number) {
  await api.delete<void>(`/posts/${postId}`);
}

export async function likePost(postId: number) {
  await api.put(`/posts/${postId}/likes/me`);
}

export async function unlikePost(postId: number) {
  await api.delete<void>(`/posts/${postId}/likes/me`);
}

export async function bookmarkPost(postId: number) {
  await api.put(`/posts/${postId}/bookmarks/me`);
}

export async function unbookmarkPost(postId: number) {
  await api.delete<void>(`/posts/${postId}/bookmarks/me`);
}

export async function recordPostView(postId: number) {
  await api.post<void>(`/posts/${postId}/views`);
}

export type SharePostResponse = { post_id: number; original_post_id: number };

export async function sharePost(postId: number) {
  const response = await api.post<SharePostResponse>(`/posts/${postId}/shares`);
  return response.data;
}

export async function sharePostWithEdit(
  postId: number,
  payload: {
    caption?: string;
  }
) {
  const response = await api.post<SharePostResponse>(`/posts/${postId}/shares`, payload);
  return response.data;
}

export async function getComments(postId: number) {
  const response = await api.get<ApiComment[]>(`/posts/${postId}/comments`);
  return response.data;
}

export async function createComment(postId: number, payload: { content: string; parent_id?: number | null }) {
  const response = await api.post<ApiComment>(`/posts/${postId}/comments`, payload);
  return response.data;
}

export async function updateComment(postId: number, commentId: number, content: string) {
  const response = await api.patch<ApiComment>(`/posts/${postId}/comments/${commentId}`, { content });
  return response.data;
}

export async function deleteComment(postId: number, commentId: number) {
  await api.delete<void>(`/posts/${postId}/comments/${commentId}`);
}

export async function likeComment(postId: number, commentId: number) {
  const response = await api.put<ApiComment>(`/posts/${postId}/comments/${commentId}/likes/me`);
  return response.data;
}

export async function unlikeComment(postId: number, commentId: number) {
  const response = await api.delete<ApiComment>(`/posts/${postId}/comments/${commentId}/likes/me`);
  return response.data;
}

export type ReportReason = 'spam' | 'harassment' | 'hate_speech' | 'violence' | 'misinformation' | 'other';

export type ReportResponse = {
  id: number;
  reporter_id: string | null;
  post_id: number | null;
  comment_id: number | null;
  reason: string;
  details: string | null;
  status: 'pending' | 'reviewed' | 'dismissed' | 'resolved';
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
};

export async function reportPost(postId: number, payload: { reason: ReportReason; details?: string | null }) {
  const response = await api.post<ReportResponse>(`/posts/${postId}/reports`, {
    reason: payload.reason,
    details: payload.details || null,
  });
  return response.data;
}

export async function reportComment(postId: number, commentId: number, payload: { reason: ReportReason; details?: string | null }) {
  const response = await api.post<ReportResponse>(`/posts/${postId}/comments/${commentId}/reports`, {
    reason: payload.reason,
    details: payload.details || null,
  });
  return response.data;
}
