'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import CoverImage from '@/features/media/CoverImage';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import Modal from '@/shared/ui/Modal';
import Tag from '@/shared/ui/Tag';
import { getStoredUser } from '@/shared/api/axios';
import AiDraftPanel from '@/features/ai/AiDraftPanel';
import { coverErrorKey, discardCover, uploadPostCover } from '@/features/media/api';
import { getTags } from '@/features/tags/api';
import { scheduleTagSuggestions, uniqueTagNames, type CatalogTag, type TagSuggestions } from '@/features/tags/suggestions';
import type { EditorPostDraft } from '@/features/posts/types';
import { useI18n } from '@/shared/i18n';

type PostEditorProps = {
  mode: 'create' | 'edit';
  postId?: number;
  isShare?: boolean;
  initialValue?: EditorPostDraft;
  userId: string;
  draftKey: string;
  onSubmit: (draft: EditorPostDraft) => Promise<boolean>;
  onDelete?: () => Promise<boolean>;
};

// Off by default: a build shows the panel only where the AI backend is enabled.
const aiDraftEnabled = process.env.NEXT_PUBLIC_AI_DRAFT_ENABLED === 'true';

const emptyDraft: EditorPostDraft = {
  title: '',
  content: '',
  tags: [],
  image: '',
};

function isEditorPostDraft(value: unknown): value is EditorPostDraft {
  if (!value || typeof value !== 'object') return false;
  const draft = value as Partial<EditorPostDraft>;
  return typeof draft.title === 'string' && typeof draft.content === 'string' &&
    typeof draft.image === 'string' &&
    (draft.coverMediaId === undefined || draft.coverMediaId === null || typeof draft.coverMediaId === 'string') &&
    Array.isArray(draft.tags) &&
    draft.tags.every((tag) => typeof tag === 'string');
}

type TagPickerProps = {
  title: string;
  content: string;
  selected: string[];
  onAdd: (tag: string) => void;
  onRemove: (tag: string) => void;
};

function useTagCatalog(interests: string[]) {
  const [catalog, setCatalog] = useState<CatalogTag[]>([]);
  const [status, setStatus] = useState<'loading' | 'error' | 'ready'>('loading');
  const request = useRef<AbortController | null>(null);

  const reload = useCallback(() => {
    request.current?.abort();
    request.current = new AbortController();
    const { signal } = request.current;
    setStatus('loading');
    setCatalog([]);
    getTags({ signal, timeout: 5000 })
      .then((items) => {
        if (signal.aborted) return;
        const preferred = new Set(interests);
        const tags = new Map<string, CatalogTag>();
        for (const item of items) {
          const name = item.name.trim().toLowerCase();
          if (name) tags.set(name, { ...item, name });
        }
        setCatalog([...tags.values()].sort((a, b) =>
          Number(preferred.has(b.name)) - Number(preferred.has(a.name)) || a.name.localeCompare(b.name)
        ));
        setStatus('ready');
      })
      .catch(() => {
        if (!signal.aborted) setStatus('error');
      });
  }, [interests]);

  useEffect(() => {
    reload();
    window.addEventListener('focus', reload);
    return () => {
      window.removeEventListener('focus', reload);
      request.current?.abort();
    };
  }, [reload]);

  return { catalog, status, reload };
}

function DraftSuggestions({
  title, content, selected, onAdd, catalog, interests,
}: Readonly<Omit<TagPickerProps, 'onRemove'> & { catalog: CatalogTag[]; interests: string[] }>) {
  const { t } = useI18n();
  const draft = useMemo(() => ({ title, content, selected, catalog, interests }), [title, content, selected, catalog, interests]);
  const [resolved, setResolved] = useState<{ draft: typeof draft; result: TagSuggestions } | null>(null);
  const [retry, setRetry] = useState(0);
  // Hide the previous buttons during render, before the old effect is cleaned up.
  const result: TagSuggestions = resolved?.draft === draft ? resolved.result : { source: 'loading', tags: [] };
  useEffect(() => scheduleTagSuggestions(draft, (next) => setResolved({ draft, result: next })), [draft, retry]);

  return (
    <section aria-labelledby="draft-tag-suggestions" className="space-y-2 rounded-2xl bg-uit-50 p-4">
      <h3 id="draft-tag-suggestions" className="text-sm font-semibold text-uit-800">{t('editorSuggestions')}</h3>
      <div aria-live="polite" className="space-y-2 text-xs text-slate-600">
        {result.source === 'loading' && <output>{t('editorFindingTags')}</output>}
        {result.source === 'interests' && result.tags.length > 0 && <p>{t('editorInterests')}</p>}
        {result.source === 'keywords' && result.tags.length > 0 && <p>{t('editorKeywords')}</p>}
        {result.source === 'remote' && result.tags.length > 0 && <p>{t('editorServerTags')}</p>}
        {result.source === 'fallback' && (
          <p>{t('editorTagFallback')} <button type="button" className="underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button></p>
        )}
        {result.source !== 'loading' && !result.tags.length && <p>{t('editorNoSuggestions')}</p>}
        {result.tags.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {result.tags.map((tag) => <Tag key={tag} label={tag} onClick={() => onAdd(tag)} />)}
          </div>
        )}
      </div>
    </section>
  );
}

function TagPicker({ title, content, selected, onAdd, onRemove }: Readonly<TagPickerProps>) {
  const { t } = useI18n();
  const user = useMemo(getStoredUser, []);
  const interests = useMemo(() => uniqueTagNames(user?.interest_tags ?? []), [user]);
  const isAdmin = user?.role?.toLowerCase() === 'admin';
  const { catalog, status, reload } = useTagCatalog(interests);
  const [tagValue, setTagValue] = useState('');
  const query = tagValue.trim().toLowerCase();
  const matches = useMemo(() => catalog.filter(({ name }) =>
    !selected.includes(name) && name.includes(query)
  ).slice(0, 10), [catalog, selected, query]);
  const add = (tag: string) => {
    if (!tag || selected.includes(tag)) return;
    onAdd(tag);
    setTagValue('');
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium text-slate-700">{t('editorTags')}</span>
        {status === 'ready' && (
          <button type="button" className="text-xs text-uit-700 underline" onClick={reload}>{t('editorRefreshTags')}</button>
        )}
      </div>
      {selected.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {selected.map((tag) => (
            <button key={tag} type="button" aria-label={t('editorRemoveTag') + ' #' + tag} onClick={() => onRemove(tag)}
              className="max-w-full break-all rounded-full bg-uit-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-uit-700">
              #{tag} {status === 'ready' && !catalog.some(({ name }) => name === tag) && (
                <span>({t(isAdmin ? 'editorNewTag' : 'editorNeedsApproval')}) </span>
              )}
              <span aria-hidden="true">×</span>
            </button>
          ))}
        </div>
      )}
      {status === 'loading' && <output>{t('tagsLoading')}</output>}
      {status === 'error' && (
        <p role="alert" className="text-sm text-rose-600">
          {t('tagsError')} <button type="button" className="underline" onClick={reload}>{t('retry')}</button>
        </p>
      )}
      {status === 'ready' && !catalog.length && <p className="text-sm text-slate-600">{t('tagsEmpty')}</p>}
      {catalog.length > 0 && (
        <DraftSuggestions title={title} content={content} selected={selected} catalog={catalog} interests={interests} onAdd={onAdd} />
      )}
      <label htmlFor="post-tag" className="block text-sm font-medium text-slate-700">{t('editorSearchTags')}</label>
      <div className="flex gap-2">
        <input
          id="post-tag"
          value={tagValue}
          onChange={(event) => setTagValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
              event.preventDefault();
              add(query);
            }
          }}
          placeholder={t('editorAddTagPlaceholder')}
          className="min-w-0 flex-1 rounded-2xl field px-4 py-2.5 text-sm"
        />
        <Button type="button" variant="outline" disabled={!query || selected.includes(query)} onClick={() => add(query)}>
          {t('editorAddTag')}
        </Button>
      </div>
      {!isAdmin && <p className="text-xs text-slate-600">{t('editorManualTags')}</p>}
      {catalog.length > 0 && (
        <div className="space-y-2">
          <p className="text-sm font-medium text-slate-700">{t('editorAvailableTags')}</p>
          {!query && matches.length > 0 && <p className="text-xs text-slate-500">{t('editorAvailableTagsHint')}</p>}
          <div aria-live="polite" className="flex flex-wrap gap-2">
            {matches.map(({ id, name }) => <Tag key={id} label={name} onClick={() => add(name)} />)}
            {!matches.length && <span className="text-sm text-slate-500">{t('editorNoMatchingTags')}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

export default function PostEditor({ mode, postId, isShare, initialValue = emptyDraft, userId, draftKey, onSubmit, onDelete }: Readonly<PostEditorProps>) {
  const { t } = useI18n();
  const draftStorageKey = userId ? `uitconnect:post-draft:${userId}:${draftKey}` : null;
  const [saving, setSaving] = useState(false);
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);
  const [draft, setDraft] = useState<EditorPostDraft>(() => {
    const fallback = { ...initialValue, tags: uniqueTagNames(initialValue.tags) };
    try {
      const saved = draftStorageKey && localStorage.getItem(draftStorageKey);
      if (!saved) return fallback;
      const parsed: unknown = JSON.parse(saved);
      return isEditorPostDraft(parsed) ? { ...parsed, tags: uniqueTagNames(parsed.tags) } : fallback;
    } catch { return fallback; }
  });
  const latest = useRef(draft);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const flushDraft = useCallback(() => {
    if (timer.current === null || !draftStorageKey) return;
    clearTimeout(timer.current);
    timer.current = null;
    try {
      localStorage.setItem(draftStorageKey, JSON.stringify(latest.current));
    } catch {
      // Storage may be disabled or full. Keep the editor usable.
    }
  }, [draftStorageKey]);

  useEffect(() => flushDraft, [flushDraft]);

  function updateDraft(updater: (previous: EditorPostDraft) => EditorPostDraft) {
    latest.current = updater(latest.current);
    setDraft(latest.current);
    if (!draftStorageKey) return;
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = setTimeout(flushDraft, 500);
  }

  async function submit(action: () => Promise<boolean>) {
    if (saving || uploading) return;
    setSaving(true);
    flushDraft();
    try {
      if (await action() && draftStorageKey) {
        try {
          localStorage.removeItem(draftStorageKey);
        } catch {
          // Storage access can be revoked during the request.
        }
      }
    } finally {
      setSaving(false);
    }
  }
  const [uploading, setUploading] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [preview, setPreview] = useState<File | null>(null);
  const hasCover = Boolean(draft.coverMediaId || draft.image);
  const discardUnattached = () => {
    if (draft.coverMediaId && draft.coverMediaId !== initialValue.coverMediaId) {
      void discardCover(draft.coverMediaId).catch(() => undefined);
    }
  };
  const [uploadError, setUploadError] = useState<ReturnType<typeof coverErrorKey> | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const titleRef = useRef<HTMLInputElement>(null);

  const titleError =
    draft.title.trim().length > 0 && draft.title.trim().length < 5
      ? t('editorTitleTooShort')
      : '';

  return (
    <div className="grid grid-cols-1 gap-6 [overflow-wrap:anywhere] xl:grid-cols-[minmax(0,1fr)_380px]">
      <fieldset disabled={saving} className="card-surface min-w-0 p-6">
        <div className="space-y-5">
          {aiDraftEnabled && mode === 'create' && (
            <AiDraftPanel
              replacesText={Boolean(draft.title.trim() || draft.content.trim())}
              onUse={({ title, content, suggested_tags }) => {
                updateDraft((prev) => ({
                  ...prev,
                  title,
                  content,
                  tags: uniqueTagNames([...prev.tags, ...suggested_tags.map(({ name }) => name)]),
                }));
                titleRef.current?.focus();
              }}
            />
          )}
          <Input ref={titleRef} id="post-title" label={t('editorTitle')} value={draft.title} onChange={(event) => updateDraft((prev) => ({ ...prev, title: event.target.value }))} placeholder={t('editorTitlePlaceholder')} className="text-lg font-semibold text-ink-900" />
          {titleError ? <p className="text-xs font-medium text-rose-600">{titleError}</p> : null}
          <label className="block space-y-2">
            <span className="text-sm font-medium text-slate-700">{t('editorContent')}</span>
            <textarea
              value={draft.content}
              onChange={(event) => updateDraft((prev) => ({ ...prev, content: event.target.value }))}
              placeholder={t('editorContentPlaceholder')}
              className="min-h-[320px] w-full rounded-2xl field px-4 py-3 text-sm leading-7 text-slate-700"
            />
          </label>
          {!isShare && <div className="space-y-3">
            <span className="text-sm font-medium text-slate-700">{t('editorCoverImage')}</span>
            <div className="flex flex-wrap items-center gap-3">
              <Button type="button" variant="outline" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
                {verifying ? t('editorVerifying') : uploading ? t('uploading') : t('editorUploadImage')}
              </Button>
              {hasCover && <Button type="button" variant="outline" disabled={uploading} onClick={() => {
                discardUnattached();
                setPreview(null);
                setUploadError(null);
                updateDraft((prev) => ({ ...prev, image: '', coverMediaId: null }));
              }}>{t('editorRemoveCover')}</Button>}
              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png"
                disabled={uploading}
                className="hidden"
                onChange={async (event) => {
                  const file = event.target.files?.[0];
                  if (!file) return;
                  event.target.value = '';
                  setUploading(true);
                  setUploadError(null);
                  try {
                    const mediaId = await uploadPostCover(file, () => setVerifying(true));
                    discardUnattached();
                    setPreview(file);
                    updateDraft((prev) => ({ ...prev, image: '', coverMediaId: mediaId }));
                  } catch (error) {
                    setUploadError(coverErrorKey(error));
                  } finally {
                    setVerifying(false);
                    setUploading(false);
                  }
                }}
              />
              {hasCover ? <span className="text-xs text-slate-500">{t('editorImageReady')}</span> : <span className="text-xs text-slate-500">{t('editorImageHint')}</span>}
            </div>
            {uploadError ? <p role="alert" className="text-sm text-rose-600">{t(uploadError)}</p> : null}
          </div>}
          <TagPicker
            title={draft.title}
            content={draft.content}
            selected={draft.tags}
            onAdd={(tag) => updateDraft((prev) => ({ ...prev, tags: uniqueTagNames([...prev.tags, tag]) }))}
            onRemove={(tag) => updateDraft((prev) => ({ ...prev, tags: prev.tags.filter((item) => item !== tag) }))}
          />
        </div>
        <div className="mt-6 flex flex-wrap justify-end gap-3 pt-5">
          {mode === 'edit' && onDelete ? (
            <Button type="button" variant="outline" disabled={uploading || saving}
              className="!bg-rose-500/10 text-rose-500 hover:!bg-rose-500/20 hover:text-rose-600"
              onClick={() => setIsDeleteOpen(true)}>
              {t('editorDeletePost')}
            </Button>
          ) : null}
          <Button
            type="button"
            onClick={() => submit(() => onSubmit(draft))}
            disabled={saving || uploading || draft.title.trim().length < 5 || !draft.content.trim()}
          >
            {mode === 'create' ? t('editorPublish') : t('profileSaveChanges')}
          </Button>
        </div>
      </fieldset>
      {onDelete && (
        <Modal
          open={isDeleteOpen}
          title={t('deleteConfirmTitle')}
          description={t('deleteConfirmDesc')}
          confirmLabel={t('editorDeletePost')}
          onCancel={() => setIsDeleteOpen(false)}
          onConfirm={() => {
            setIsDeleteOpen(false);
            return submit(onDelete);
          }}
        />
      )}

      <aside className="card-surface p-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-semibold text-slate-900">{t('editorPreviewTitle')}</h3>
            <p className="text-sm text-slate-500">{t('editorPreviewDesc')}</p>
          </div>
          <span className="shrink-0 whitespace-nowrap rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-600">{t('editorPreview')}</span>
        </div>
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap gap-2">
            {draft.tags.length ? draft.tags.map((tag) => <Tag key={tag} label={tag} />) : <span className="text-sm text-slate-400">{t('editorNoTags')}</span>}
          </div>
          <h4 className="text-2xl font-bold leading-tight text-slate-900">{draft.title || t('editorTitlePreview')}</h4>
          {hasCover ? (
            <div className="relative h-52 overflow-hidden rounded-3xl">
              <CoverImage mediaId={draft.coverMediaId} postId={postId} preview={preview} legacy={draft.image} alt={t('editorPreview')} />
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded-3xl bg-uit-50 text-sm text-slate-400">
              {t('editorImagePreview')}
            </div>
          )}
          <div className="space-y-4 text-sm leading-7 text-slate-600">
            {(draft.content || t('editorContentPreview')).split('\n\n').map((paragraph) => (
              <p key={paragraph}>{paragraph}</p>
            ))}
          </div>
        </div>
      </aside>
    </div>
  );
}
