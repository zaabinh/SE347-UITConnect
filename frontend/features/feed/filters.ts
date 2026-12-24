import type { CatalogTag } from '@/features/tags/useTagCatalog';

export function feedUrl(query: string, changes: { tab?: string; tag?: string | null; q?: string }) {
  const params = new URLSearchParams(query);
  for (const [key, value] of Object.entries(changes)) {
    if (!value || (key === 'tab' && value === 'for-you')) params.delete(key);
    else params.set(key, value);
  }
  const result = params.toString();
  return result ? '/feed?' + result : '/feed';
}

// A hashtag starts a whitespace-delimited token. C# and URL fragments stay plain text.
export function parseFeedSearch(raw: string) {
  const tokens = raw.trim().split(/\s+/);
  const hashtags = tokens.filter((word) => word.startsWith('#'));
  if (!hashtags.length) return { search: raw.trim() };
  if (hashtags.length > 1) return { error: 'feedMultipleTags' } as const;
  const hashtag = hashtags[0].slice(1);
  if (!hashtag || hashtag.startsWith('#')) return { error: 'feedInvalidTag' } as const;
  return { hashtag, search: tokens.filter((word) => word !== hashtags[0]).join(' ') };
}

function tagKey(value: string) {
  return value.trim().normalize('NFC').toLowerCase();
}

export function resolveFeedSearch(raw: string, slug: string | null, tags: readonly CatalogTag[]) {
  const parsed = parseFeedSearch(raw);
  if (parsed.error) return { error: parsed.error };
  if (slug === null && !parsed.hashtag) return { search: parsed.search };

  // A hashtag can be a display name (#C++) while the URL uses its slug (cpp).
  const bySlug = (key: string) => tags.find((item) => tagKey(item.slug) === key);
  const filter = slug === null ? undefined : bySlug(tagKey(slug));
  if (slug !== null && !filter) return { error: 'feedUnknownTag' } as const;
  const key = parsed.hashtag && tagKey(parsed.hashtag);
  const tag = key ? bySlug(key) ?? tags.find((item) => tagKey(item.name) === key) : filter;
  if (!tag) return { error: 'feedUnknownTag' } as const;
  if (filter && filter.id !== tag.id) return { error: 'feedMultipleTags' } as const;
  return { search: parsed.search, tag };
}
