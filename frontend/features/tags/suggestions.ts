import type { getTags } from '@/features/tags/api';

export type CatalogTag = Awaited<ReturnType<typeof getTags>>[number];

type DraftContext = {
  title: string;
  content: string;
  selected: string[];
  catalog: CatalogTag[];
  interests: string[];
};

export type TagSuggestions = {
  source: 'interests' | 'loading' | 'keywords' | 'remote' | 'fallback';
  tags: string[];
};

// Internal ranking boundary only. No HTTP client until the CoreAPI contract is approved.
export type SuggestTags = (
  query: { title: string; content: string; selected_tags: string[]; limit: number },
  signal: AbortSignal
) => Promise<Array<CatalogTag & { reason?: string }>>;

const limit = 5;

export function uniqueTagNames(names: string[]) {
  return Array.from(new Set(names.map((name) => name.trim().toLowerCase()).filter(Boolean)));
}

// Only use catalog identities for selected names. A fresh ranking can include
// tags approved after the last GET /tags, including names absent from that list.
function rankedNames(items: CatalogTag[], catalog: CatalogTag[], selected: Set<string>) {
  const chosen = catalog.filter((tag) => selected.has(tag.name.trim().toLowerCase()));
  const ids = new Set(chosen.map((tag) => tag.id));
  const slugs = new Set(chosen.map((tag) => tag.slug));
  const names = new Set(selected);
  const result: string[] = [];
  for (const item of items) {
    const name = item.name.trim().toLowerCase();
    if (!name || names.has(name) || ids.has(item.id) || slugs.has(item.slug)) continue;
    ids.add(item.id);
    slugs.add(item.slug);
    names.add(name);
    result.push(name);
    if (result.length === limit) break;
  }
  return result;
}

function excerpt(text: string, max: number) {
  // Bound the work even for a long article, keeping full Unicode code points.
  return Array.from(text.trim().slice(0, 2 * max)).slice(0, max).join('');
}

function words(text: string) {
  const folded = text.toLowerCase().normalize('NFD').replaceAll(/\p{M}/gu, '').replaceAll('đ', 'd');
  // Match whole terms and phrases, keeping C#, C++ and Node.js distinct.
  return folded.match(/[\p{L}\p{N}]+(?:\.[\p{L}\p{N}]+)*[+#]*/gu)?.join(' ') ?? '';
}

function keywordMatches(title: string, content: string, available: string[], interests: Set<string>) {
  const headline = ' ' + words(title) + ' ';
  const body = ' ' + words(content) + ' ';
  return available
    .map((tag) => {
      const phrase = ' ' + words(tag) + ' ';
      const score = phrase.trim() ? 4 * Number(headline.includes(phrase)) + 2 * Number(body.includes(phrase)) : 0;
      return { tag, score, preferred: interests.has(tag) };
    })
    .filter(({ score }) => score > 0)
    .sort((a, b) => b.score - a.score || Number(b.preferred) - Number(a.preferred) || a.tag.localeCompare(b.tag))
    .slice(0, limit)
    .map(({ tag }) => tag);
}

export function scheduleTagSuggestions(
  draft: DraftContext,
  update: (result: TagSuggestions) => void,
  suggest?: SuggestTags
) {
  const title = excerpt(draft.title, 255);
  const content = excerpt(draft.content, 1500);
  const selected = new Set(uniqueTagNames(draft.selected));
  const available = uniqueTagNames(draft.catalog.map((tag) => tag.name)).filter((tag) => !selected.has(tag));
  const interests = new Set(uniqueTagNames(draft.interests));

  if (Array.from(title).length < 5 && Array.from(content).length < 20) {
    update({ source: 'interests', tags: available.filter((tag) => interests.has(tag)).slice(0, limit) });
    return;
  }
  if (!suggest && !available.length) {
    update({ source: 'keywords', tags: [] });
    return;
  }

  update({ source: 'loading', tags: [] });
  const controller = new AbortController();
  const { signal } = controller;
  let timeout: ReturnType<typeof setTimeout>;
  const local = () => keywordMatches(title, content, available, interests);
  const fallback = () => {
    if (signal.aborted) return;
    controller.abort();
    update({ source: 'fallback', tags: local() });
  };

  const debounce = setTimeout(async () => {
    if (!suggest) {
      update({ source: 'keywords', tags: local() });
      return;
    }
    timeout = setTimeout(fallback, 3000);
    try {
      const items = await suggest({ title, content, selected_tags: [...selected], limit }, signal);
      if (signal.aborted) return;
      const tags = rankedNames(items, draft.catalog, selected);
      update({ source: 'remote', tags });
    } catch {
      fallback();
    } finally {
      clearTimeout(timeout);
    }
  }, 700);

  return () => {
    clearTimeout(debounce);
    clearTimeout(timeout);
    controller.abort();
  };
}
