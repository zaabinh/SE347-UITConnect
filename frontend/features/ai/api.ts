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

export type AiModerationFlag = {
  category: 'spam' | 'harassment' | 'hate_speech' | 'violence' | 'misinformation' | 'other';
  quote: string | null;
  explanation: string;
};

export type AiModerationSuggestion = {
  summary: string;
  flags: AiModerationFlag[];
  truncated: boolean;
  prompt_version: string;
};

// CoreAPI answers within 20 seconds by default, so this only catches a stalled connection.
const TIMEOUT = 30000;

export async function generateDraft(payload: AiDraftRequest, signal: AbortSignal) {
  const response = await api.post<AiDraft>('/ai/drafts', payload, { signal, timeout: TIMEOUT });
  return response.data;
}

export async function suggestModeration(postId: number, language: 'vi' | 'en', signal: AbortSignal) {
  const response = await api.post<AiModerationSuggestion>(
    `/ai/posts/${postId}/moderation-suggestions`, { language }, { signal, timeout: TIMEOUT }
  );
  return response.data;
}
