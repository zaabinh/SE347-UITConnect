'use client';

import { api } from '@/shared/api/axios';

export type AiDraftRequest = {
  topic: string;
  key_points: string[];
  tone: 'neutral' | 'friendly' | 'academic';
  language: 'vi' | 'en';
};

export type AiDraft = {
  title: string;
  content: string;
  suggested_tags: Array<{ id: number; name: string; slug: string }>;
  prompt_version: string;
};

export async function generateDraft(payload: AiDraftRequest, signal: AbortSignal) {
  // CoreAPI answers within 20 seconds by default, so this only catches a stalled connection.
  const response = await api.post<AiDraft>('/ai/drafts', payload, { signal, timeout: 30000 });
  return response.data;
}
