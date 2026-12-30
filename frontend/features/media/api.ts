'use client';

import axios from 'axios';
import { api, type ProblemDetails } from '@/shared/api/axios';

class ImageUploadError extends Error {
  constructor(readonly code: string, message: string) {
    super(message);
  }
}

export function coverErrorKey(error: unknown) {
  const code = axios.isAxiosError<ProblemDetails>(error) ? error.response?.data?.code
    : error instanceof ImageUploadError ? error.code : undefined;
  switch (code) {
    case 'PAYLOAD_TOO_LARGE': return 'coverTooLarge';
    case 'MEDIA_TYPE_NOT_ALLOWED': return 'coverUnsupported';
    case 'MEDIA_INVALID_IMAGE': return 'coverInvalid';
    case 'BAD_REQUEST': // POST /media/images: the content is not the declared type.
    case 'MEDIA_METADATA_MISMATCH': return 'coverMismatch';
    case 'MEDIA_UPLOAD_EXPIRED': return 'coverExpired';
    case 'MEDIA_VERIFICATION_BUSY': return 'coverBusy';
    case 'RATE_LIMITED': return 'coverRateLimited';
    case 'MEDIA_STORAGE_UNAVAILABLE': return 'coverStorageUnavailable';
    case 'MEDIA_NOT_UPLOADED': return 'coverNotUploaded';
    default: return 'editorUploadFailed';
  }
}

function checkImage(file: File) {
  if (!file.size) throw new ImageUploadError('MEDIA_INVALID_IMAGE', 'Choose a non-empty image.');
  if (file.size > 5 * 1024 * 1024) throw new ImageUploadError('PAYLOAD_TOO_LARGE', 'Image must be 5 MiB or smaller.');
  if (!['image/jpeg', 'image/png'].includes(file.type)) throw new ImageUploadError('MEDIA_TYPE_NOT_ALLOWED', 'Choose a JPEG or PNG image.');
}

const AVATAR_MAX_SIDE = 512;

// The server refuses images over 8 million pixels, which a normal phone photo exceeds.
// Any browser problem returns the original file, and the server then decides.
async function shrinkAvatar(file: File) {
  if (!['image/jpeg', 'image/png'].includes(file.type)) return file;
  try {
    // 'from-image' applies the phone's rotation, which the canvas copy would otherwise lose.
    const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
    try {
      const scale = AVATAR_MAX_SIDE / Math.max(bitmap.width, bitmap.height);
      if (scale >= 1) return file;
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      const context = canvas.getContext('2d');
      if (!context) return file;
      context.imageSmoothingQuality = 'high';
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, file.type, 0.9));
      return blob?.type === file.type ? new File([blob], file.name, { type: file.type }) : file;
    } finally {
      bitmap.close();
    }
  } catch {
    return file;
  }
}

// Avatars go through the API, unlike post covers, and get a permanent public address.
export async function uploadImage(original: File) {
  const file = await shrinkAvatar(original);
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
  upload: { url: string; headers: { 'Content-Type': string }; max_size_bytes: number; expires_at: string };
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

const MAX_BUSY_RETRIES = 15;
const BUSY_DELAY_MS = 3000;

async function completeCover(id: string, expiresAt: number) {
  let busyRetries = 0;
  let delay = 0;
  for (let attempt = 0; attempt < 60; attempt += 1) {
    if (delay) {
      if (Date.now() + delay >= expiresAt) break;
      await new Promise((resolve) => setTimeout(resolve, delay));
    }
    // A background tab may resume well after its timer was due.
    if (Date.now() >= expiresAt) break;
    try {
      const { data } = await api.put<Completion>(`/media/${encodeURIComponent(id)}/completion`, undefined, { timeout: 120000 });
      if (data.media_id !== id) throw new Error('Unexpected media response.');
      if (data.status === 'ready') return id;
      if (data.status !== 'verifying') throw new Error('Unexpected verification status.');
      delay = Math.min(5, Math.max(1, data.retry_after_seconds ?? 2)) * 1000;
    } catch (error) {
      if (!axios.isAxiosError<ProblemDetails>(error) || error.response?.status !== 503 ||
          error.response.data?.code !== 'MEDIA_VERIFICATION_BUSY' || busyRetries >= MAX_BUSY_RETRIES) {
        throw error;
      }
      busyRetries += 1;
      delay = BUSY_DELAY_MS;
    }
  }
  throw new ImageUploadError('MEDIA_UPLOAD_EXPIRED', 'Image verification timed out.');
}

export async function uploadPostCover(file: File, onVerifying: () => void) {
  checkImage(file);
  const deadline = Date.now() + 300_000;
  const { data: intent } = await api.post<UploadIntent>('/media/upload-intents', {
    purpose: 'post_cover', filename: file.type === 'image/png' ? 'cover.png' : 'cover.jpg',
    content_type: file.type, size_bytes: file.size,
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
    const expiry = Date.parse(upload.expires_at);
    return await completeCover(id, Number.isFinite(expiry) ? Math.min(deadline, expiry) : deadline);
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
