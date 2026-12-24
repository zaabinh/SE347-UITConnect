'use client';

import { useEffect, useState } from 'react';
import { getTags } from '@/features/tags/api';

export type CatalogTag = Awaited<ReturnType<typeof getTags>>[number];

// Posts contain display names. Only the catalog knows their canonical slugs.
export function tagForName(tags: readonly CatalogTag[], name: string) {
  return tags.find((tag) => tag.name === name);
}

export function tagHref(slug: string) {
  return '/tags/' + encodeURIComponent(slug);
}

export function useTagCatalog(enabled: boolean) {
  const [tags, setTags] = useState<CatalogTag[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setFailed(false);
    getTags({ signal, timeout: 5000 })
      .then((items) => {
        if (!signal.aborted) setTags([...items].sort((a, b) => a.name.localeCompare(b.name)));
      })
      .catch(() => { if (!signal.aborted) setFailed(true); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [attempt, enabled]);

  return { tags, loading, failed, retry: () => setAttempt((n) => n + 1) };
}
