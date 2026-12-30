import { isAxiosError } from 'axios';
import type { ProblemDetails } from '@/shared/api/axios';

// Server errors hide their detail, so the problem code decides what the user reads.
export function readProblem(error: unknown): { code?: string; resetAt?: Date } {
  if (!isAxiosError<ProblemDetails>(error)) return {};
  const code = error.response?.data?.code;
  const seconds = Number(error.response?.headers['retry-after']);
  if (code !== 'AI_QUOTA_EXCEEDED' || !(seconds > 0)) return { code };
  return { code, resetAt: new Date(Date.now() + seconds * 1000) };
}
