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

export function resolveFeedSearch(raw: string, slug: string | null, tags: readonly CatalogTag[]) {
  const parsed = parseFeedSearch(raw);
  if (parsed.error) return { error: parsed.error };
  const token = parsed.hashtag ?? slug;
  if (token === null) return { search: parsed.search };
  const key = token.toLowerCase();
  if (parsed.hashtag && slug && slug.toLowerCase() !== key) return { error: 'feedMultipleTags' } as const;
  const tag = tags.find((item) => item.slug.toLowerCase() === key)
    ?? (parsed.hashtag ? tags.find((item) => item.name.toLowerCase() === key) : undefined);
  if (!tag) return { error: 'feedUnknownTag' } as const;
  return { search: parsed.search, tag };
}
