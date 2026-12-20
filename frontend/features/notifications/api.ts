'use client';

import { api } from '@/shared/api/axios';

export type NotificationItem = {
  id: number;
  user_id: string;
  actor_id: string | null;
  type: string;
  title: string;
  message: string | null;
  is_read: boolean;
  post_id: number | null;
  comment_id: number | null;
  report_id: number | null;
  created_at: string;
};

export async function getMyNotifications(unreadOnly = false) {
  const response = await api.get<NotificationItem[]>('/notifications', {
    params: { unread_only: unreadOnly },
  });
  return response.data;
}

export async function markNotificationRead(notificationId: number) {
  const response = await api.put<NotificationItem>(`/notifications/${notificationId}/read`);
  return response.data;
}

export async function deleteReadNotification(notificationId: number) {
  await api.delete<void>(`/notifications/${notificationId}`);
}
