'use client';

import { useEffect, useRef } from 'react';
import { createRefresher, subscribeRealtime, type RealtimeEvent } from '@/shared/realtime/client';

type Options = {
  /** Silently reload from REST. Reject to retry; ignore results that became stale. */
  refresh: () => Promise<unknown>;
  /** Return true when the event was handled and needs no reload. */
  onEvent?: (event: RealtimeEvent) => boolean;
  delay: number;
  jitter?: number;
};

/** Reload REST data when signals for `topic` arrive; REST stays the source of truth. */
export function useRealtime(topic: string | null, { refresh, onEvent, delay, jitter }: Options) {
  const latest = useRef({ refresh, onEvent });

  useEffect(() => {
    latest.current = { refresh, onEvent };
  });

  useEffect(() => {
    if (topic === null) return;
    const refresher = createRefresher(() => latest.current.refresh(), delay, jitter);
    const unsubscribe = subscribeRealtime(topic, (event) => {
      if (!latest.current.onEvent?.(event)) refresher.request();
    });
    return () => {
      unsubscribe();
      refresher.dispose();
    };
  }, [topic, delay, jitter]);
}
