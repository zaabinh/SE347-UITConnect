'use client';

import Image from 'next/image';
import AuthPanel from '@/features/landing/components/AuthPanel';
import LandingCollage from '@/features/landing/components/LandingCollage';
import { useI18n } from '@/shared/i18n';

export default function LandingPage() {
  const { t } = useI18n();

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">

      {/* ================= HEADER ================= */}
      <div className="w-full">
        <div className="mx-auto max-w-[1440px] px-6 lg:px-12 py-4 flex items-start justify-between">
          <div className="inline-flex items-center gap-3 bg-forum-surface rounded-2xl px-4 py-3 border border-slate-100">
            <Image
              src="/images/uit.png"
              alt="UIT logo"
              width={40}
              height={40}
              className="h-10 w-10 object-contain"
            />
            <div>
              <h2 className="text-xl font-bold text-slate-900">
                UITConnect
              </h2>
              <p className="text-xs text-slate-500 font-medium">
                {t('landingTagline')}
              </p>
            </div>
          </div>

          <div className="hidden lg:block w-[380px]" />
        </div>
      </div>

      {/* ================= MAIN ================= */}
      <div className="flex-1 flex items-center">
        <div className="mx-auto max-w-[1500px] w-full px-6 lg:px-12">

          <div className="grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,1.2fr)_minmax(0,0.9fr)_minmax(0,1.7fr)] gap-12 lg:gap-10 items-center py-10">

            {/* ===== LEFT: HERO ===== */}
            <div className="relative z-10 lg:-translate-y-10">
              <div aria-hidden className="pointer-events-none absolute -left-6 top-8 h-64 w-64 rounded-full bg-[#9eafc9]/15 blur-3xl dark:bg-[#7891b2]/[0.07]" />
              {/* Sizes scale with the viewport so the long middle word stays inside its column. */}
              <h1 className="relative font-black leading-[0.98] tracking-tight text-[clamp(3.75rem,7vw,6.75rem)]">
                <span className="block text-ink-900">{t('landingHeroBuild')}</span>
                <span className="block pb-2 text-[#416da8] dark:text-[#95b1d8] text-[clamp(2rem,3.6vw,4rem)]">
                  {t('landingHeroCollaborate')}
                </span>
                <span className="flex flex-wrap items-baseline gap-x-3">
                  <span className="text-ink-500 text-[clamp(1.5rem,2.5vw,2.5rem)]">{t('landingHeroAnd')}</span>
                  <span className="text-ink-800">{t('landingHeroLaunch')}</span>
                </span>
              </h1>
              <p className="relative mt-6 max-w-md text-base leading-relaxed text-ink-500 lg:text-lg">
                {t('landingDescription')}
              </p>
            </div>

            {/* ===== CENTER: COLLAGE ===== */}
            <div className="relative hidden justify-center xl:flex">
              <LandingCollage />
            </div>

            {/* ===== RIGHT: AUTH ===== */}
            <div className="lg:sticky lg:top-4 flex justify-end">
              <AuthPanel />
            </div>

          </div>
        </div>
      </div>
    </div>
  );
}
