'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { FiZap } from 'react-icons/fi';
import { suggestModeration, type AiModerationFlag, type AiModerationSuggestion } from '@/features/ai/api';
import { readProblem } from '@/features/ai/errors';
import { useI18n } from '@/shared/i18n';

const categoryLabels = {
  spam: 'reportSpam', harassment: 'reportHarassment', hate_speech: 'reportHate',
  violence: 'reportViolence', misinformation: 'reportMisinformation', other: 'reportOther',
} as const satisfies Record<AiModerationFlag['category'], string>;

const errorMessages = {
  AI_QUOTA_EXCEEDED: 'aiDraftQuota',
  AI_CONTENT_BLOCKED: 'aiModerationBlocked',
  AI_CONTEXT_CHANGED: 'aiModerationChanged',
  POST_ALREADY_MODERATED: 'aiModerationNotPending',
  NOT_FOUND: 'aiModerationNotPending',
} as const;

type ReviewError = {
  message: (typeof errorMessages)[keyof typeof errorMessages] | 'aiModerationUnavailable';
  resetAt?: Date;
};

export default function AiModerationPanel({ postId }: Readonly<{ postId: number }>) {
  const { t, locale } = useI18n();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ReviewError | null>(null);
  const [result, setResult] = useState<AiModerationSuggestion | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  const review = async () => {
    if (loading) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError(null);
    // The post may have changed, so old advice must not stay next to a new error.
    setResult(null);
    try {
      const suggestion = await suggestModeration(postId, locale, controller.signal);
      if (!controller.signal.aborted) setResult(suggestion);
    } catch (failure) {
      const { code, resetAt } = readProblem(failure);
      const message = errorMessages[code as keyof typeof errorMessages] ?? 'aiModerationUnavailable';
      if (!controller.signal.aborted) setError({ message, resetAt });
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  return (
    <div className="my-2 min-w-64 max-w-xl space-y-2">
      <button
        type="button"
        aria-label={`${t(loading ? 'aiModerationLoading' : 'aiModerationReview')} #${postId}`}
        aria-disabled={loading}
        onClick={review}
        className={`inline-flex items-center gap-1 rounded-lg bg-uit-100/70 px-2 py-1 text-xs hover:bg-uit-200 ${loading ? 'cursor-not-allowed opacity-60' : ''}`}
      >
        <FiZap aria-hidden className="h-3 w-3 shrink-0" />
        {t(loading ? 'aiModerationLoading' : 'aiModerationReview')}
      </button>
      {error && (
        <p role="alert" className="text-xs font-medium text-rose-600">
          {t(error.message)}
          {error.resetAt && ` ${t('aiDraftResetAt')} ${error.resetAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}.`}
        </p>
      )}
      <output className="block">
        {result && (
          <div className="space-y-2 whitespace-normal rounded-2xl bg-uit-50 p-3 text-xs leading-5 text-slate-700">
            <p>{result.summary}</p>
            {result.flags.length > 0 ? (
              <ul className="space-y-2">
                {result.flags.map((flag, index) => (
                  <li key={index}>
                    <span className="mr-2 rounded-lg bg-amber-100 px-2 py-0.5 font-semibold text-amber-700">{t(categoryLabels[flag.category])}</span>
                    {flag.explanation}
                    {flag.quote && <q className="mt-1 block break-words text-slate-600">{flag.quote}</q>}
                  </li>
                ))}
              </ul>
            ) : <p className="font-medium">{t('aiModerationNoFlags')}</p>}
            {result.truncated && <p className="font-medium">{t('aiModerationTruncated')}</p>}
            <p>
              {t('aiModerationDecide')}{' '}
              <Link href={`/post/${postId}`} target="_blank" className="underline">{t('aiModerationOpenPost')}</Link>
            </p>
          </div>
        )}
      </output>
    </div>
  );
}
