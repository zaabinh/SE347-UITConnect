'use client';

import { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import Image from 'next/image';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import Tag from '@/shared/ui/Tag';
import { getErrorDetail, getStoredUser } from '@/shared/api/axios';
import { uploadImage } from '@/features/media/api';
import { getTags } from '@/features/tags/api';
import type { EditorPostDraft } from '@/features/posts/types';
import { useI18n } from '@/shared/i18n';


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

type TagSuggestionsProps = {
  tagValue: string;
  selected: string[];
  onSelect: (tag: string) => void;
};

function TagSuggestions({ tagValue, selected, onSelect }: Readonly<TagSuggestionsProps>) {
  const { t } = useI18n();
  const [dbTags, setDbTags] = useState<string[]>([]);
  const [tagStatus, setTagStatus] = useState<'loading' | 'error' | 'ready'>('loading');
  const [retry, setRetry] = useState(0);
  const deferredTagValue = useDeferredValue(tagValue);

  useEffect(() => {
    let isMounted = true;

    setTagStatus('loading');
    getTags()
      .then((items) => {
        if (!isMounted) {
          return;
        }

        const tagNames = items.map((tag) => tag.name.trim().toLowerCase()).filter(Boolean);
        setDbTags(Array.from(new Set(tagNames)).sort((a, b) => a.localeCompare(b)));
        setTagStatus('ready');
      })
      .catch(() => {
        if (isMounted) {
          setTagStatus('error');
        }
      });

    return () => {
      isMounted = false;
    };
  }, [retry]);

  const interestTags = useMemo(() => {
    const storedUser = getStoredUser();
    return Array.from(
      new Set((storedUser?.interest_tags ?? []).map((tag) => tag.trim().toLowerCase()).filter(Boolean))
    );
  }, []);

  const recommendedTags = useMemo(() => {
    const normalized = deferredTagValue.trim().toLowerCase();
    const selectedTags = new Set(selected.map((tag) => tag.toLowerCase()));
    const interestTagSet = new Set(interestTags);
    const available = dbTags.filter((tag) => !selectedTags.has(tag) && tag.includes(normalized));
    return available.sort((a, b) => Number(interestTagSet.has(b)) - Number(interestTagSet.has(a))).slice(0, 10);
  }, [dbTags, deferredTagValue, selected, interestTags]);

  if (tagStatus === 'loading') return <output>{t('tagsLoading')}</output>;
  if (tagStatus === 'error') {
    return (
      <p role="alert">
        {t('tagsError')} <button type="button" className="underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button>
      </p>
    );
  }
  if (!recommendedTags.length) {
    return <span className="text-sm text-slate-400">{t('editorNoMatchingTags')}</span>;
  }
  return recommendedTags.map((tag) => <Tag key={tag} label={tag} onClick={() => onSelect(tag)} />);
}

export default function PostEditor({ mode, initialValue = emptyDraft, onSubmit, onDelete }: Readonly<PostEditorProps>) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<EditorPostDraft>(initialValue);
  const [tagValue, setTagValue] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  const titleError =
    draft.title.trim().length > 0 && draft.title.trim().length < 5
      ? t('editorTitleTooShort')
      : '';

  const addTag = () => {
    const nextTag = tagValue.trim().toLowerCase();
    if (!nextTag || draft.tags.includes(nextTag)) return;
    setDraft((prev) => ({ ...prev, tags: [...prev.tags, nextTag] }));
    setTagValue('');
  };

  const addSuggestedTag = (tag: string) => {
    if (draft.tags.includes(tag)) return;
    setDraft((prev) => ({ ...prev, tags: [...prev.tags, tag] }));
    setTagValue('');
  };

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
      <section className="card-surface p-6">
        <div className="space-y-5">
          <Input id="post-title" label={t('editorTitle')} value={draft.title} onChange={(event) => setDraft((prev) => ({ ...prev, title: event.target.value }))} placeholder={t('editorTitlePlaceholder')} className="bg-uit-50/60 text-lg font-semibold text-ink-900 ring-1 ring-uit-200 placeholder:text-ink-400 focus:bg-forum-surface focus:ring-2 focus:ring-uit-400" />
          {titleError ? <p className="text-xs font-medium text-rose-600">{titleError}</p> : null}
          <label className="block space-y-2">
            <span className="text-sm font-medium text-slate-700">{t('editorContent')}</span>
            <textarea
              value={draft.content}
              onChange={(event) => setDraft((prev) => ({ ...prev, content: event.target.value }))}
              placeholder={t('editorContentPlaceholder')}
              className="min-h-[320px] w-full rounded-2xl border border-slate-200 px-4 py-3 text-sm leading-7 text-slate-700 outline-none transition-all duration-200 focus:border-forum-primary"
            />
          </label>
          <div className="space-y-3">
            <span className="text-sm font-medium text-slate-700">{t('editorCoverImage')}</span>
            <div className="flex flex-wrap items-center gap-3">
              <Button type="button" variant="outline" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
                {uploading ? t('uploading') : t('editorUploadImage')}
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
                    setUploadError(getErrorDetail(error, t('editorUploadFailed')));
                  } finally {
                    setUploading(false);
                  }
                }}
              />
              {draft.image ? <span className="text-xs text-slate-500">{t('editorImageReady')}</span> : <span className="text-xs text-slate-500">{t('editorImageHint')}</span>}
            </div>
            {uploadError ? <p role="alert" className="text-sm text-rose-600">{uploadError}</p> : null}
          </div>
          <div className="space-y-3">
            <span className="text-sm font-medium text-slate-700">{t('editorTags')}</span>
            <div className="flex gap-3">
              <input
                value={tagValue}
                onChange={(event) => setTagValue(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault();
                    addTag();
                  }
                }}
                placeholder={t('editorAddTagPlaceholder')}
                className="flex-1 rounded-2xl border border-slate-200 px-4 py-2.5 text-sm outline-none transition-all duration-200 focus:border-forum-primary"
              />
              <Button type="button" variant="outline" onClick={addTag}>
                {t('editorAddTag')}
              </Button>
            </div>
            <div className="flex flex-wrap gap-2">
              {draft.tags.map((tag) => (
                <Tag key={tag} label={tag} onClick={() => setDraft((prev) => ({ ...prev, tags: prev.tags.filter((item) => item !== tag) }))} />
              ))}
            </div>
            <div className="rounded-[24px] border border-slate-200 bg-slate-50/80 p-4">
              <p className="text-xs font-semibold uppercase tracking-[0.24em] text-slate-500">{t('editorAvailableTags')}</p>
              <p className="mt-2 text-xs text-slate-400">{t('editorAvailableTagsHint')}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                <TagSuggestions tagValue={tagValue} selected={draft.tags} onSelect={addSuggestedTag} />
              </div>
            </div>
          </div>
        </div>
        <div className="mt-6 flex flex-wrap justify-end gap-3 border-t border-slate-200 pt-5">
          {mode === 'edit' && onDelete ? (
            <Button type="button" variant="outline" className="border-rose-200 text-rose-500 hover:border-rose-300 hover:text-rose-600" onClick={onDelete}>
              {t('editorDeletePost')}
            </Button>
          ) : null}
          <Button
            type="button"
            onClick={() => onSubmit(draft)}
            disabled={uploading || !draft.title.trim() || draft.title.trim().length < 5 || !draft.content.trim()}
          >
            {mode === 'create' ? t('editorPublish') : t('profileSaveChanges')}
          </Button>
        </div>
      </section>

      <aside className="card-surface p-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-semibold text-slate-900">{t('editorPreviewTitle')}</h3>
            <p className="text-sm text-slate-500">{t('editorPreviewDesc')}</p>
          </div>
          <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-600">{t('editorPreview')}</span>
        </div>
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap gap-2">
            {draft.tags.length ? draft.tags.map((tag) => <Tag key={tag} label={tag} />) : <span className="text-sm text-slate-400">{t('editorNoTags')}</span>}
          </div>
          <h4 className="text-2xl font-bold leading-tight text-slate-900">{draft.title || t('editorTitlePreview')}</h4>
          {draft.image ? (
            <div className="relative h-52 overflow-hidden rounded-3xl border border-slate-200">
              <Image src={draft.image} alt={t('editorPreview')} fill className="object-cover" />
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded-3xl border border-dashed border-slate-300 bg-slate-50 text-sm text-slate-400">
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
