'use client';

import { api } from '@/shared/api/axios';

function checkImage(file: File) {
  if (!file.size) throw new Error('Choose a non-empty image.');
  if (file.size > 5 * 1024 * 1024) throw new Error('Image must be 5 MiB or smaller.');
  if (!['image/jpeg', 'image/png'].includes(file.type)) throw new Error('Choose a JPEG or PNG image.');
}

// The existing multipart API is still used by profile and onboarding avatars.
export async function uploadImage(file: File) {
  checkImage(file);
  const form = new FormData();
  form.append('file', file);
  const response = await api.post<{ url: string }>('/media/images', form, {
    headers: { 'Content-Type': undefined },
  });
  return response.data.url;
}

type UploadIntent = {
  media_id: string;
  upload: { url: string; headers: { 'Content-Type': string }; max_size_bytes: number };
};
type Completion = { media_id: string; status: 'ready' | 'verifying'; retry_after_seconds?: number };

function privateUrl(value: string) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || !url.hostname.endsWith('.r2.cloudflarestorage.com') ||
      url.username || url.password || url.port) throw new Error('Invalid media endpoint.');
  return value;
}

export async function discardCover(mediaId: string) {
  await api.delete(`/media/${encodeURIComponent(mediaId)}`);
}

export async function uploadPostCover(file: File, onVerifying: () => void) {
  checkImage(file);
  const { data: intent } = await api.post<UploadIntent>('/media/upload-intents', {
    purpose: 'post_cover', filename: file.name, content_type: file.type, size_bytes: file.size,
  });
  const { upload, media_id: id } = intent;
  try {
    if (file.size > upload.max_size_bytes || upload.headers['Content-Type'] !== file.type) {
      throw new Error('Image does not match upload intent.');
    }
    // This signed PUT is independent of the API session. Never forward the UITConnect JWT.
    const url = privateUrl(upload.url);
    const result = await fetch(url, {
      method: 'PUT', body: file, headers: { 'Content-Type': file.type },
      credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error',
      signal: AbortSignal.timeout(60000),
    }).catch(() => null);
    if (result && !result.ok) throw new Error('Image upload failed.');
    // A timeout can happen after the object arrived. Completion checks it before any retry.
    onVerifying();
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const { data } = await api.put<Completion>(`/media/${encodeURIComponent(id)}/completion`, undefined, { timeout: 120000 });
      if (data.media_id !== id) throw new Error('Unexpected media response.');
      if (data.status === 'ready') return id;
      if (data.status !== 'verifying') break;
      await new Promise((resolve) => setTimeout(resolve, Math.min(5, Math.max(1, data.retry_after_seconds ?? 2)) * 1000));
    }
    throw new Error('Image verification timed out.');
  } catch (error) {
    // A dropped connection may prevent cancellation. The server also expires abandoned uploads.
    await discardCover(id).catch(() => undefined);
    throw error;
  }
}

export async function getCoverUrl(mediaId: string, postId?: number) {
  const { data } = await api.get<{ url: string }>(`/media/${encodeURIComponent(mediaId)}/access-url`, {
    params: postId === undefined ? undefined : { post_id: postId },
  });
  return privateUrl(data.url);
}
