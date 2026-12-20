type DraftContext = {
  title: string;
  content: string;
  selected: string[];
  catalog: string[];
  interests: string[];
};

export type TagSuggestions = {
  source: 'interests' | 'loading' | 'keywords' | 'remote' | 'fallback';
  tags: string[];
};

// Connect the approved client here when API-01 includes draft suggestions.
// Until then no draft leaves the editor for ranking.
export type SuggestTags = (
  query: { title: string; content: string; selected_tags: string[]; limit: number },
  signal: AbortSignal
) => Promise<string[]>;

const limit = 5;

export function uniqueTagNames(names: string[]) {
  return Array.from(new Set(names.map((name) => name.trim().toLowerCase()).filter(Boolean)));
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
  const available = uniqueTagNames(draft.catalog).filter((tag) => !selected.has(tag));
  const interests = new Set(uniqueTagNames(draft.interests));

  if (!available.length) {
    update({ source: 'keywords', tags: [] });
    return;
  }
  if (title.length < 5 && content.length < 20) {
    update({ source: 'interests', tags: available.filter((tag) => interests.has(tag)).slice(0, limit) });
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
      const names = await suggest({ title, content, selected_tags: [...selected], limit }, signal);
      if (signal.aborted) return;
      const tags = uniqueTagNames(names).filter((tag) => available.includes(tag)).slice(0, limit);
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
