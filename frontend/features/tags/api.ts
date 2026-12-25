'use client';

import { api } from '@/shared/api/axios';

export async function getTags(options?: { signal: AbortSignal; timeout: number }) {
  const response = await api.get<Array<{ id: number; name: string; slug: string }>>('/tags', options);
  return response.data;
}
