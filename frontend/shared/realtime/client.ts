'use client';

import { API_BASE_URL, getAccessToken, onAuthChange, refreshAccessToken } from '@/shared/api/axios';

/** Events addressed to the signed-in user rather than to a topic. */
export const USER_TOPIC = '';

export type RealtimeEvent = {
  /**
   * Server event type, or a local one:
   * `sync` - events may have been missed, read REST again;
   * `reset` - the signed-in user changed, drop private state.
   */
  type: string;
  topic: string | null;
  data: Record<string, unknown>;
};

type Listener = (event: RealtimeEvent) => void;

const SILENCE_MS = 60_000;
const STABLE_MS = 30_000;
const LINGER_MS = 5_000;
const MAX_BACKOFF_MS = 30_000;
const RESYNC_SPREAD_MS = 2_000;
const UNAUTHENTICATED = 4401;
// Protocol error, account not allowed, realtime disabled: retrying cannot help.
const FATAL_CODES = new Set([4400, 4403, 4404]);

type Timer = ReturnType<typeof setTimeout> | undefined;

const listeners = new Map<string, Set<Listener>>();
let socket: WebSocket | null = null;
let ready = false;
let stopped = false;
let refreshTried = false;
let attempt = 0;
let identity: string | null = null;
let watching = false;
let retryTimer: Timer;
let silenceTimer: Timer;
let stableTimer: Timer;
let lingerTimer: Timer;
let refreshTimer: Timer;
let resyncTimer: Timer;

function tokenClaims(token: string | null): { sub?: string; exp?: number } {
  try {
    const payload = (token ?? '').split('.')[1].replaceAll('-', '+').replaceAll('_', '/');
    return JSON.parse(atob(payload));
  } catch {
    return {};
  }
}

function currentUser() {
  return tokenClaims(getAccessToken()).sub ?? null;
}

function emit(topic: string, event: RealtimeEvent) {
  listeners.get(topic)?.forEach((listener) => listener(event));
}

function emitAll(type: 'sync' | 'reset') {
  Array.from(listeners.keys()).forEach((topic) => emit(topic, { type, topic, data: {} }));
}

function send(message: Record<string, string>) {
  if (socket?.readyState === 1) socket.send(JSON.stringify(message));
}

function disconnect() {
  const previous = socket;
  socket = null;
  ready = false;
  clearTimeout(silenceTimer);
  clearTimeout(stableTimer);
  clearTimeout(refreshTimer);
  clearTimeout(resyncTimer);
  previous?.close();
}

function scheduleReconnect() {
  cancelRetry();
  const ceiling = Math.min(MAX_BACKOFF_MS, 1000 * 2 ** attempt);
  attempt += 1;
  // Full jitter keeps clients from returning together after a server restart.
  retryTimer = setTimeout(connect, Math.max(250, Math.random() * ceiling));
}

function armSilenceTimer() {
  clearTimeout(silenceTimer);
  silenceTimer = setTimeout(() => {
    disconnect();
    scheduleReconnect();
  }, SILENCE_MS);
}

async function renewSession() {
  try {
    if (await refreshAccessToken()) connect();
  } catch {
    scheduleReconnect();
  }
}

function handleClose(code: number) {
  disconnect();
  if (FATAL_CODES.has(code)) {
    stopped = true;
  } else if (code !== UNAUTHENTICATED) {
    scheduleReconnect();
  } else if (refreshTried) {
    stopped = true;
  } else {
    refreshTried = true;
    void renewSession();
  }
}

function handleReady() {
  ready = true;
  refreshTried = false;
  // Only a connection that lasts resets the backoff, not one that merely opened.
  stableTimer = setTimeout(() => { attempt = 0; }, STABLE_MS);
  listeners.forEach((_, topic) => {
    if (topic !== USER_TOPIC) send({ type: 'subscribe', topic });
  });
  emit(USER_TOPIC, { type: 'sync', topic: null, data: {} });
}

function handleExpiring(expiresAt: number) {
  clearTimeout(refreshTimer);
  // Spread tabs out: the first refresh reaches the others through the storage event.
  refreshTimer = setTimeout(() => {
    if ((tokenClaims(getAccessToken()).exp ?? 0) > expiresAt) send({ type: 'auth', token: getAccessToken() ?? '' });
    else refreshAccessToken().catch(() => {});
  }, Math.random() * 20_000);
}

function handleMessage(raw: unknown) {
  armSilenceTimer();
  let event: RealtimeEvent & { v?: number };
  try {
    event = JSON.parse(String(raw));
  } catch {
    return;
  }
  if (event?.v !== 1) return;
  if (event.type === 'ready') {
    handleReady();
  } else if (event.type === 'auth.expiring') {
    handleExpiring(Number(event.data.expires_at));
  } else if (event.type === 'resync') {
    clearTimeout(resyncTimer);
    resyncTimer = setTimeout(() => emitAll('sync'), Math.random() * RESYNC_SPREAD_MS);
  } else if (event.type === 'subscribed' && event.topic) {
    // Read REST only after the topic is live, so nothing falls in between.
    emit(event.topic, { ...event, type: 'sync' });
  } else if (event.type !== 'heartbeat') {
    emit(event.topic ?? USER_TOPIC, event);
  }
}

function cancelRetry() {
  clearTimeout(retryTimer);
  retryTimer = undefined;
}

function connect() {
  cancelRetry();
  const token = getAccessToken();
  if (socket || stopped || !token || !API_BASE_URL || !listeners.size || typeof WebSocket === 'undefined') return;
  identity = currentUser();
  const current = new WebSocket(`${API_BASE_URL.replace(/^http/, 'ws')}/ws`);
  socket = current;
  armSilenceTimer();
  current.onopen = () => send({ type: 'auth', token: getAccessToken() ?? '' });
  current.onmessage = (message) => { if (socket === current) handleMessage(message.data); };
  current.onclose = (event) => { if (socket === current) handleClose(event.code); };
}

function reconnectNow() {
  if (!socket && listeners.size) connect();
}

function handleAuthChange() {
  const user = currentUser();
  if (user !== identity) {
    identity = user;
    disconnect();
    cancelRetry();
    attempt = 0;
    stopped = false;
    refreshTried = false;
    emitAll('reset');
    connect();
  } else if (ready) {
    send({ type: 'auth', token: getAccessToken() ?? '' });
  } else {
    reconnectNow();
  }
}

function watchBrowser() {
  if (watching) return;
  watching = true;
  identity = currentUser();
  onAuthChange(handleAuthChange);
  window.addEventListener('storage', (event) => {
    if (event.key === 'access_token' || event.key === null) handleAuthChange();
  });
  window.addEventListener('online', reconnectNow);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible') return;
    if (ready) emitAll('sync');
    else reconnectNow();
  });
}

/** Listen to a topic. All listeners in a tab share one connection. */
export function subscribeRealtime(topic: string, listener: Listener) {
  watchBrowser();
  clearTimeout(lingerTimer);
  let group = listeners.get(topic);
  if (!group) {
    group = new Set();
    listeners.set(topic, group);
    if (ready && topic !== USER_TOPIC) send({ type: 'subscribe', topic });
  }
  group.add(listener);
  // One new attempt per mounted screen, e.g. after the profile was completed.
  stopped = false;
  if (!retryTimer) connect();

  return () => {
    group.delete(listener);
    if (group.size || listeners.get(topic) !== group) return;
    listeners.delete(topic);
    if (ready && topic !== USER_TOPIC) send({ type: 'unsubscribe', topic });
    if (listeners.size) return;
    // Navigation unmounts everything for a moment; keep the connection across it.
    clearTimeout(lingerTimer);
    lingerTimer = setTimeout(() => {
      if (listeners.size) return;
      cancelRetry();
      disconnect();
    }, LINGER_MS);
  };
}

/** Merge bursts into one request at a time and retry failures a few times. */
export function createRefresher(load: () => Promise<unknown>, delay: number, jitter = 0) {
  let timer: Timer;
  let running = false;
  let again = false;
  let failures = 0;
  let disposed = false;

  const schedule = (wait: number) => {
    if (disposed || timer) return;
    if (running) {
      again = true;
      return;
    }
    timer = setTimeout(run, wait);
  };
  const run = async () => {
    timer = undefined;
    running = true;
    let retry = false;
    try {
      await load();
      failures = 0;
    } catch {
      failures += 1;
      retry = failures <= 5;
    }
    running = false;
    if (again || retry) {
      again = false;
      schedule(retry ? 1000 * 2 ** failures : delay);
    }
  };
  return {
    request: () => schedule(delay + Math.random() * jitter),
    dispose: () => {
      disposed = true;
      clearTimeout(timer);
    },
  };
}
