'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';
import { isAxiosError } from 'axios';
import { FiChevronDown, FiZap } from 'react-icons/fi';
import Button from '@/shared/ui/Button';
import Input from '@/shared/ui/Input';
import type { ProblemDetails } from '@/shared/api/axios';
import { generateDraft, type AiDraft, type AiDraftRequest } from '@/features/ai/api';
import { useI18n } from '@/shared/i18n';

const MAX_POINTS = 8;
const MAX_POINT_LENGTH = 300;
const tones = [
  { value: 'neutral', label: 'aiDraftToneNeutral' },
  { value: 'friendly', label: 'aiDraftToneFriendly' },
  { value: 'academic', label: 'aiDraftToneAcademic' },
] as const satisfies ReadonlyArray<{ value: AiDraftRequest['tone']; label: string }>;

const errorMessages = {
  AI_QUOTA_EXCEEDED: 'aiDraftQuota',
  AI_CONTENT_BLOCKED: 'aiDraftBlocked',
  VALIDATION_ERROR: 'aiDraftInvalid',
} as const;

type DraftError = {
  message: (typeof errorMessages)[keyof typeof errorMessages] | 'aiDraftUnavailable';
  resetAt?: Date;
};

// Server errors hide their detail, so the problem code decides what the user reads.
function describeError(error: unknown): DraftError {
  if (!isAxiosError<ProblemDetails>(error)) return { message: 'aiDraftUnavailable' };
  const code = error.response?.data?.code as keyof typeof errorMessages;
  const message = errorMessages[code] ?? 'aiDraftUnavailable';
  const seconds = Number(error.response?.headers['retry-after']);
  if (message !== 'aiDraftQuota' || !(seconds > 0)) return { message };
  return { message, resetAt: new Date(Date.now() + seconds * 1000) };
}

type AiDraftPanelProps = {
  replacesText: boolean;
  onUse: (draft: AiDraft) => void;
};

export default function AiDraftPanel({ replacesText, onUse }: Readonly<AiDraftPanelProps>) {
  const { t, locale } = useI18n();
  const [open, setOpen] = useState(false);
  const [topic, setTopic] = useState('');
  const [points, setPoints] = useState('');
  const [tone, setTone] = useState<AiDraftRequest['tone']>('neutral');
  const [language, setLanguage] = useState<AiDraftRequest['language'] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<DraftError | null>(null);
  const [result, setResult] = useState<AiDraft | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  const keyPoints = points.split('\n').map((point) => point.trim()).filter(Boolean);
  const pointsInvalid = keyPoints.length > MAX_POINTS || keyPoints.some((point) => point.length > MAX_POINT_LENGTH);
  // The API counts code points, so an emoji is one character here too.
  const topicReady = Array.from(topic.trim()).length >= 5;
  const draftLanguage = language ?? locale;

  const generate = async (event: FormEvent) => {
    event.preventDefault();
    if (loading || !topicReady || pointsInvalid) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError(null);
    try {
      const draft = await generateDraft(
        { topic: topic.trim(), key_points: keyPoints, tone, language: draftLanguage },
        controller.signal
      );
      if (!controller.signal.aborted) setResult(draft);
    } catch (failure) {
      if (!controller.signal.aborted) setError(describeError(failure));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  // Announced instead of the whole draft; focus stays on the submit button.
  let status = '';
  if (loading) status = t('aiDraftGenerating');
  else if (result) status = t('aiDraftResult');

  const cancel = () => {
    request.current?.abort();
    setLoading(false);
  };

  return (
    <section aria-labelledby="ai-draft-toggle" className="rounded-2xl bg-uit-50 p-4">
      <button
        id="ai-draft-toggle"
        type="button"
        aria-expanded={open}
        aria-controls="ai-draft-panel"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center gap-2 text-left text-sm font-semibold text-uit-800"
      >
        <FiZap aria-hidden className="h-4 w-4 shrink-0" />
        <span className="min-w-0 flex-1">{t('aiDraftOpen')}</span>
        <FiChevronDown aria-hidden className={`h-4 w-4 shrink-0 transition-transform duration-200 ${open ? 'rotate-180' : ''}`} />
      </button>
      <div id="ai-draft-panel" hidden={!open} className="mt-4 space-y-4">
        <p className="text-xs leading-5 text-slate-600">{t('aiDraftPrivacy')}</p>
        <form onSubmit={generate} className="space-y-4">
          <Input
            id="ai-draft-topic"
            label={t('aiDraftTopic')}
            value={topic}
            maxLength={200}
            required
            onChange={(event) => setTopic(event.target.value)}
            placeholder={t('aiDraftTopicPlaceholder')}
          />
          <label className="block space-y-2">
            <span className="text-sm font-medium text-slate-700">{t('aiDraftPoints')}</span>
            <textarea
              id="ai-draft-points"
              value={points}
              rows={4}
              aria-invalid={pointsInvalid}
              aria-describedby="ai-draft-points-hint"
              onChange={(event) => setPoints(event.target.value)}
              placeholder={t('aiDraftPointsPlaceholder')}
              className="block w-full resize-y rounded-2xl field px-4 py-3 text-sm leading-6 text-slate-700"
            />
          </label>
          <p id="ai-draft-points-hint" className={`text-xs ${pointsInvalid ? 'font-medium text-rose-600' : 'text-slate-600'}`}>
            {t('aiDraftPointsHint')}
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-2">
              <span className="text-sm font-medium text-slate-700">{t('aiDraftTone')}</span>
              <select
                id="ai-draft-tone"
                value={tone}
                onChange={(event) => setTone(event.target.value as AiDraftRequest['tone'])}
                className="w-full rounded-xl field px-3 py-2 text-sm"
              >
                {tones.map(({ value, label }) => <option key={value} value={value}>{t(label)}</option>)}
              </select>
            </label>
            <label className="block space-y-2">
              <span className="text-sm font-medium text-slate-700">{t('aiDraftLanguage')}</span>
              <select
                id="ai-draft-language"
                value={draftLanguage}
                onChange={(event) => setLanguage(event.target.value as AiDraftRequest['language'])}
                className="w-full rounded-xl field px-3 py-2 text-sm"
              >
                <option value="vi">Tiếng Việt</option>
                <option value="en">English</option>
              </select>
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="submit"
              disabled={!topicReady || pointsInvalid}
              aria-disabled={loading}
              className={loading ? 'cursor-not-allowed opacity-60' : ''}
            >
              {t(loading ? 'aiDraftGenerating' : 'aiDraftGenerate')}
            </Button>
            {loading && <Button type="button" variant="outline" onClick={cancel}>{t('cancel')}</Button>}
            <span className="text-xs text-slate-600">{t('aiDraftUsage')}</span>
          </div>
        </form>
        {error && (
          <p role="alert" className="text-sm text-rose-600">
            {t(error.message)}
            {error.resetAt && ` ${t('aiDraftResetAt')} ${error.resetAt.toLocaleTimeString(
              locale === 'vi' ? 'vi-VN' : 'en-US', { hour: '2-digit', minute: '2-digit' }
            )}.`}
          </p>
        )}
        <p role="status" className="sr-only">{status}</p>
        {result && (
          <div className="space-y-3 rounded-2xl bg-forum-surface p-4">
            <p className="text-xs font-semibold text-slate-600">{t('aiDraftResult')}</p>
            <p className="text-lg font-bold leading-tight text-slate-900">{result.title}</p>
            <p className="scroll-panel max-h-72 overflow-y-auto whitespace-pre-line text-sm leading-7 text-slate-700">{result.content}</p>
            {result.suggested_tags.length > 0 && (
              <p className="text-sm text-uit-700">{result.suggested_tags.map(({ name }) => `#${name}`).join(' ')}</p>
            )}
            {replacesText && <p className="text-xs font-medium text-slate-700">{t('aiDraftReplaceWarning')}</p>}
            <div className="flex flex-wrap gap-3">
              <Button
                type="button"
                disabled={loading}
                onClick={() => {
                  onUse(result);
                  setResult(null);
                  setOpen(false);
                }}
              >
                {t(replacesText ? 'aiDraftReplace' : 'aiDraftUse')}
              </Button>
              <Button type="button" variant="outline" onClick={() => setResult(null)}>{t('aiDraftDiscard')}</Button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
