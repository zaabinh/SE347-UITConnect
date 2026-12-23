'use client';

import { api, getAccessToken } from '@/lib/axios';

type RealtimeEvent = { event?: string; event_id?: string; data?: Record<string, unknown>; [key: string]: unknown };

let socket: WebSocket | null = null;
let stopRequested = false;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let authPollTimer: ReturnType<typeof setInterval> | null = null;
let reconnectAttempt = 0;
const postSubscriptions = new Map<number, number>();
const seenEventIds = new Set<string>();

function emit(event: RealtimeEvent) {
  window.dispatchEvent(new CustomEvent('uitconnect:realtime', { detail: event }));
}

async function resyncNotifications(reconnected = false) {
  try {
    const response = await api.get('/users/me/notifications');
    const countResponse = await api.get('/users/me/notifications/unread-count');
    window.dispatchEvent(new CustomEvent('uitconnect:notifications-resynced', {
      detail: { notifications: response.data, unread_count: countResponse.data.unread_count },
    }));
    if (reconnected) window.dispatchEvent(new Event('uitconnect:reconnected'));
  } catch {
    // Reconnect backoff will retry resync on the next successful connection.
  }
}

function connect() {
  if (stopRequested || typeof window === 'undefined') return;
  if (socket && socket.readyState < WebSocket.CLOSING) return;
  const token = getAccessToken();
  const apiUrl = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (!token || !apiUrl) return;
  const url = new URL(apiUrl);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  url.pathname = `${url.pathname.replace(/\/$/, '')}/ws/notifications`;
  const current = new WebSocket(url, ['uitconnect.notifications.v1', 'bearer', token]);
  socket = current;
  current.onopen = () => {
    reconnectAttempt = 0;
    void resyncNotifications(true);
    for (const postId of postSubscriptions.keys()) current.send(JSON.stringify({ type: 'subscribe_post', post_id: postId }));
  };
  current.onmessage = (message) => {
    try {
      const event = JSON.parse(message.data) as RealtimeEvent;
      if (event.event_id && seenEventIds.has(event.event_id)) return;
      if (event.event_id) {
        seenEventIds.add(event.event_id);
        if (seenEventIds.size > 500) seenEventIds.delete(seenEventIds.values().next().value as string);
      }
      if (event.event === 'server.ping') current.send(JSON.stringify({ type: 'pong' }));
      else if (event.event && event.event !== 'server.pong') {
        if (event.event === 'notification.created') {
          void resyncNotifications();
        }
        emit(event);
      }
    } catch {
      // Ignore malformed frames and keep the connection available.
    }
  };
  current.onclose = (closeEvent) => {
    const closeCode = closeEvent.code;
    if (socket === current) socket = null;
    if (stopRequested) return;
    if (closeCode === 4401) {
      void api.get('/auth/me').then(connect).catch(() => { stopRequested = true; });
      return;
    }
    if (closeCode === 4403) {
      stopRequested = true;
      return;
    }
    reconnectAttempt += 1;
    const base = Math.min(1000 * 2 ** Math.min(reconnectAttempt, 5), 30000);
    retryTimer = setTimeout(connect, base * (0.75 + Math.random() * 0.5));
  };
  current.onerror = () => current.close();
}

export function startRealtimeNotifications() {
  stopRequested = false;
  connect();
  const handleAuthUpdated = () => {
    stopRequested = false;
    connect();
  };
  const handleAuthCleared = () => {
    stopRequested = true;
    if (retryTimer) clearTimeout(retryTimer);
    retryTimer = null;
    socket?.close(1000, 'Authentication cleared');
    socket = null;
  };
  window.addEventListener('uitconnect:auth-updated', handleAuthUpdated);
  window.addEventListener('uitconnect:auth-cleared', handleAuthCleared);
  if (authPollTimer) clearInterval(authPollTimer);
  authPollTimer = setInterval(() => {
    if (!socket && getAccessToken()) connect();
  }, 3000);
  return () => {
    stopRequested = true;
    if (retryTimer) clearTimeout(retryTimer);
    retryTimer = null;
    if (authPollTimer) clearInterval(authPollTimer);
    authPollTimer = null;
    window.removeEventListener('uitconnect:auth-updated', handleAuthUpdated);
    window.removeEventListener('uitconnect:auth-cleared', handleAuthCleared);
    socket?.close(1000, 'Client stopped');
    socket = null;
  };
}

export function subscribeToPost(postId: number) {
  const count = postSubscriptions.get(postId) || 0;
  postSubscriptions.set(postId, count + 1);
  if (!count && socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: 'subscribe_post', post_id: postId }));
  }
  return () => {
    const currentCount = postSubscriptions.get(postId) || 0;
    if (currentCount > 1) {
      postSubscriptions.set(postId, currentCount - 1);
      return;
    }
    postSubscriptions.delete(postId);
    if (currentCount && socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: 'unsubscribe_post', post_id: postId }));
    }
  };
}
