'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import Image from 'next/image';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import Tag from '@/shared/ui/Tag';
import { getErrorDetail, getStoredUser } from '@/shared/api/axios';
import { uploadImage } from '@/features/media/api';
import { getTags } from '@/features/tags/api';
import { scheduleTagSuggestions, uniqueTagNames, type TagSuggestions } from '@/features/tags/suggestions';
import { useI18n } from '@/shared/i18n';
import type { EditorPostDraft } from '@/features/posts/types';

type PostEditorProps = {
  mode: 'create' | 'edit';
  initialValue?: EditorPostDraft;
  onSubmit: (draft: EditorPostDraft) => void;
  onDelete?: () => void;
};

const emptyDraft: EditorPostDraft = {
  title: '',
  content: '',
  tags: [],
  image: '',
};

type TagPickerProps = {
  title: string;
  content: string;
  selected: string[];
  onAdd: (tag: string) => void;
  onRemove: (tag: string) => void;
};

function useTagCatalog() {
  const [catalog, setCatalog] = useState<string[]>([]);
  const [status, setStatus] = useState<'loading' | 'error' | 'ready'>('loading');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setStatus('loading');
    getTags({ signal, timeout: 5000 })
      .then((items) => {
        if (signal.aborted) return;
        setCatalog(uniqueTagNames(items.map((tag) => tag.name)).sort((a, b) => a.localeCompare(b)));
        setStatus('ready');
      })
      .catch(() => {
        if (!signal.aborted) setStatus('error');
      });

    return () => controller.abort();
  }, [retry]);

  return { catalog, status, reload: () => setRetry((n) => n + 1) };
}

function DraftSuggestions({
  title, content, selected, onAdd, catalog,
}: Readonly<Omit<TagPickerProps, 'onRemove'> & { catalog: string[] }>) {
  const { t } = useI18n();
  const [result, setResult] = useState<TagSuggestions>({ source: 'loading', tags: [] });
  const [retry, setRetry] = useState(0);
  const interests = useMemo(() => getStoredUser()?.interest_tags ?? [], []);

  useEffect(() => scheduleTagSuggestions(
    { title, content, selected, catalog, interests },
    setResult
  ), [title, content, selected, catalog, interests, retry]);

  return (
    <section aria-labelledby="draft-tag-suggestions" className="space-y-2 rounded-2xl border border-uit-100 bg-uit-50/40 p-4">
      <h3 id="draft-tag-suggestions" className="text-sm font-semibold text-uit-800">{t('editorSuggestions')}</h3>
      <div aria-live="polite" className="space-y-2 text-xs text-slate-600">
        {result.source === 'loading' && <output>{t('editorFindingTags')}</output>}
        {result.source === 'interests' && <p>{t(result.tags.length ? 'editorInterests' : 'editorWriteFirst')}</p>}
        {result.source === 'keywords' && result.tags.length > 0 && <p>{t('editorKeywords')}</p>}
        {result.source === 'fallback' && (
          <p>{t('editorTagFallback')} <button type="button" className="underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button></p>
        )}
        {result.source !== 'loading' && result.source !== 'interests' && !result.tags.length && <p>{t('editorNoSuggestions')}</p>}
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
  const { catalog, status, reload } = useTagCatalog();
  const [tagValue, setTagValue] = useState('');
  const query = tagValue.trim().toLowerCase();
  const matches = query ? catalog.filter((tag) => !selected.includes(tag) && tag.includes(query)).slice(0, 10) : [];
  const add = (tag: string) => {
    if (!tag || selected.includes(tag)) return;
    onAdd(tag);
    setTagValue('');
  };

  return (
    <div className="space-y-3">
      {selected.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {selected.map((tag) => (
            <button key={tag} type="button" aria-label={t('editorRemoveTag') + ' #' + tag} onClick={() => onRemove(tag)}
              className="max-w-full break-all rounded-full bg-uit-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-uit-700">
              #{tag} {status === 'ready' && !catalog.includes(tag) && <span>({t('editorNewTag')}) </span>}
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
      {catalog.length > 0 && <DraftSuggestions title={title} content={content} selected={selected} catalog={catalog} onAdd={onAdd} />}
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
          placeholder={t('editorAddPlaceholder')}
          className="min-w-0 flex-1 rounded-2xl border border-slate-200 px-4 py-2.5 text-sm outline-none focus:border-forum-primary"
        />
        <Button type="button" variant="outline" disabled={!query || selected.includes(query)} onClick={() => add(query)}>
          {t('editorAddTag')}
        </Button>
      </div>
      <p className="text-xs text-slate-600">{t('editorManualTags')}</p>
      {status === 'ready' && query && (
        <div aria-live="polite" className="flex flex-wrap gap-2">
          {matches.map((tag) => <Tag key={tag} label={tag} onClick={() => add(tag)} />)}
          {!matches.length && <span className="text-sm text-slate-500">{t('editorNoMatches')}</span>}
        </div>
      )}
    </div>
  );
}

export default function PostEditor({ mode, initialValue = emptyDraft, onSubmit, onDelete }: Readonly<PostEditorProps>) {
  const [draft, setDraft] = useState<EditorPostDraft>(() => ({ ...initialValue, tags: uniqueTagNames(initialValue.tags) }));
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  const titleError =
    draft.title.trim().length > 0 && draft.title.trim().length < 5
      ? 'Title must be at least 5 characters.'
      : '';

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
      <section className="card-surface p-6">
        <div className="space-y-5">
          <Input id="post-title" label="Title" value={draft.title} onChange={(event) => setDraft((prev) => ({ ...prev, title: event.target.value }))} placeholder="Write a strong headline" />
          {titleError ? <p className="text-xs font-medium text-rose-600">{titleError}</p> : null}
          <label className="block space-y-2">
            <span className="text-sm font-medium text-slate-700">Content</span>
            <textarea
              value={draft.content}
              onChange={(event) => setDraft((prev) => ({ ...prev, content: event.target.value }))}
              placeholder="Share the problem, the decisions you made, and what others can learn from it."
              className="min-h-[320px] w-full rounded-2xl border border-slate-200 px-4 py-3 text-sm leading-7 text-slate-700 outline-none transition-all duration-200 focus:border-forum-primary"
            />
          </label>
          <div className="space-y-3">
            <span className="text-sm font-medium text-slate-700">Cover image</span>
            <div className="flex flex-wrap items-center gap-3">
              <Button type="button" variant="outline" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
                {uploading ? 'Uploading...' : 'Upload image'}
              </Button>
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
                  setUploadError('');
                  try {
                    const url = await uploadImage(file);
                    setDraft((prev) => ({ ...prev, image: url }));
                  } catch (error) {
                    setUploadError(getErrorDetail(error, 'Unable to upload image.'));
                  } finally {
                    setUploading(false);
                  }
                }}
              />
              {draft.image ? <span className="text-xs text-slate-500">Image ready</span> : <span className="text-xs text-slate-500">Choose a JPEG or PNG up to 5 MiB</span>}
            </div>
            {uploadError ? <p role="alert" className="text-sm text-rose-600">{uploadError}</p> : null}
          </div>
          <TagPicker
            title={draft.title}
            content={draft.content}
            selected={draft.tags}
            onAdd={(tag) => setDraft((prev) => ({ ...prev, tags: uniqueTagNames([...prev.tags, tag]) }))}
            onRemove={(tag) => setDraft((prev) => ({ ...prev, tags: prev.tags.filter((item) => item !== tag) }))}
          />
        </div>
        <div className="mt-6 flex flex-wrap justify-end gap-3 border-t border-slate-200 pt-5">
          {mode === 'edit' && onDelete ? (
            <Button type="button" variant="outline" className="border-rose-200 text-rose-500 hover:border-rose-300 hover:text-rose-600" onClick={onDelete}>
              Delete post
            </Button>
          ) : null}
          <Button
            type="button"
            onClick={() => onSubmit(draft)}
            disabled={uploading || !draft.title.trim() || draft.title.trim().length < 5 || !draft.content.trim()}
          >
            {mode === 'create' ? 'Publish post' : 'Save changes'}
          </Button>
        </div>
      </section>

      <aside className="card-surface p-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-semibold text-slate-900">Preview post</h3>
            <p className="text-sm text-slate-500">Check the final reading experience before publishing.</p>
          </div>
          <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-600">Preview</span>
        </div>
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap gap-2">
            {draft.tags.length ? draft.tags.map((tag) => <Tag key={tag} label={tag} />) : <span className="text-sm text-slate-400">No tags yet</span>}
          </div>
          <h4 className="text-2xl font-bold leading-tight text-slate-900">{draft.title || 'Your post title will appear here'}</h4>
          {draft.image ? (
            <div className="relative h-52 overflow-hidden rounded-3xl border border-slate-200">
              <Image src={draft.image} alt="Preview" fill className="object-cover" />
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded-3xl border border-dashed border-slate-300 bg-slate-50 text-sm text-slate-400">
              Upload an image to preview it here
            </div>
          )}
          <div className="space-y-4 text-sm leading-7 text-slate-600">
            {(draft.content || 'Your content preview will appear here.').split('\n\n').map((paragraph) => (
              <p key={paragraph}>{paragraph}</p>
            ))}
          </div>
        </div>
      </aside>
    </div>
  );
}
