'use client';

import { FiBookmark, FiMessageSquare, FiSearch } from 'react-icons/fi';
import { useI18n } from '@/shared/i18n';

const topics = [
  { icon: FiSearch, title: 'landingDiscover', detail: 'landingDiscoverDetail' },
  { icon: FiMessageSquare, title: 'landingDiscuss', detail: 'landingDiscussDetail' },
  { icon: FiBookmark, title: 'landingSave', detail: 'landingSaveDetail' },
] as const;

export default function LandingCollage() {
  const { t } = useI18n();

  return (
    <ul className="hidden w-full max-w-sm space-y-6 pt-16 lg:block">
      {topics.map(({ icon: Icon, title, detail }) => (
        <li key={title} className="flex gap-4 rounded-2xl border border-blue-100 bg-white p-5 shadow-card even:translate-x-5">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700">
            <Icon className="h-5 w-5" aria-hidden />
          </span>
          <div>
            <h2 className="font-semibold text-slate-900">{t(title)}</h2>
            <p className="mt-1 text-sm leading-6 text-slate-600">{t(detail)}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}
