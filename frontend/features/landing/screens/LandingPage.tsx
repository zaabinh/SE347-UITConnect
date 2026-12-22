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
          <div className="inline-flex items-center gap-3 bg-white rounded-2xl px-4 py-3 shadow-sm border border-slate-100">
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

          <div className="grid lg:grid-cols-[1.2fr_0.9fr_1.7fr] gap-12 lg:gap-10 items-center">

            {/* ===== LEFT: HERO ===== */}
            <div className="relative z-10 lg:-translate-y-10">
              <div aria-hidden className="pointer-events-none absolute -left-10 -top-6 h-72 w-72 rounded-full bg-uit-200/50 blur-3xl" />
              <div aria-hidden className="pointer-events-none absolute left-20 top-40 h-60 w-60 rounded-full bg-ai-cyan/20 blur-3xl" />
              {/* Sizes scale with the viewport so the long middle word stays inside its column. */}
              <h1 className="relative font-black leading-[0.90] tracking-tight text-[clamp(4.5rem,9.5vw,10rem)]">
                <span className="block bg-gradient-to-r from-uit-900 to-uit-600 bg-clip-text text-transparent">{t('landingHeroBuild')}</span>
                <span className="block bg-gradient-to-r from-uit-600 to-ai-cyan bg-clip-text pb-2 text-transparent text-[clamp(2.75rem,5vw,6rem)]">
                  {t('landingHeroCollaborate')}
                </span>
                <span className="block">
                  <span className="mr-3 text-ink-400 text-[clamp(1.75rem,3vw,3.5rem)]">{t('landingHeroAnd')}</span>
                  <span className="bg-gradient-to-r from-uit-700 to-ai-violet bg-clip-text text-transparent">{t('landingHeroLaunch')}</span>
                </span>
              </h1>
              <p className="relative mt-6 max-w-md text-lg font-medium leading-relaxed text-ink-500 lg:text-xl">
                {t('landingDescription')}
              </p>
            </div>

            {/* ===== CENTER: COLLAGE ===== */}
            <div className="relative flex justify-center lg:-ml-20">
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
