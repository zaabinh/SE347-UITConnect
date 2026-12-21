'use client';

import { api } from '@/shared/api/axios';

export async function getTags() {
  const response = await api.get<Array<{ id: number; name: string; slug: string }>>('/tags');
  return response.data;
}
