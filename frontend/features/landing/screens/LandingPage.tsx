'use client';

import Image from 'next/image';
import AuthPanel from '@/features/landing/components/AuthPanel';
import LandingCollage from '@/features/landing/components/LandingCollage';
import { useI18n } from '@/shared/i18n';

export default function LandingPage() {
  const { t } = useI18n();

  return (
    <div className="relative isolate min-h-screen overflow-x-clip bg-slate-50 flex flex-col">
      <div aria-hidden className="soft-grid pointer-events-none absolute inset-0 -z-10 [mask-image:radial-gradient(60%_60%_at_25%_45%,black,transparent)]" />

      {/* ================= HEADER ================= */}
      <div className="w-full">
        <div className="mx-auto max-w-[1440px] px-6 lg:px-12 py-4 flex items-start justify-between">
          <div className="inline-flex items-center gap-3 cursor-default select-none bg-forum-surface rounded-2xl px-4 py-3 shadow-card">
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

          <div className="grid gap-12 py-10 lg:grid-cols-2 lg:gap-10 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.4fr)] items-center">

            {/* ===== LEFT: HERO ===== */}
            <div className="relative lg:-translate-y-10">
              <div aria-hidden className="pointer-events-none absolute -left-10 -top-6 h-72 w-72 rounded-full bg-uit-200/50 blur-3xl dark:bg-uit-600/15" />
              <div aria-hidden className="pointer-events-none absolute left-20 top-40 h-60 w-60 rounded-full bg-ai-cyan/20 blur-3xl dark:bg-ai-cyan/[0.07]" />
              {/* Sizes scale with the viewport so the long middle word stays inside its column. */}
              <h1 className="relative font-black leading-[0.95] tracking-tight text-[clamp(4rem,7vw,6.75rem)]">
                <span className="block w-fit bg-gradient-to-r from-uit-900 to-uit-600 bg-clip-text text-transparent motion-safe:animate-rise dark:from-[#dbe8ff] dark:to-uit-400">
                  {t('landingHeroBuild')}
                </span>
                <span className="block w-fit bg-gradient-to-r from-uit-600 to-ai-cyan bg-clip-text pb-2 text-[clamp(2.5rem,4.3vw,4.25rem)] text-transparent motion-safe:animate-rise [animation-delay:100ms] dark:from-uit-400 dark:to-ai-cyan">
                  {t('landingHeroCollaborate')}
                </span>
                <span className="flex items-baseline gap-3 motion-safe:animate-rise [animation-delay:200ms]">
                  <span className="text-ink-400 text-[clamp(1.5rem,2.4vw,2.4rem)]">{t('landingHeroAnd')}</span>
                  <span className="bg-gradient-to-r from-uit-700 to-ai-violet bg-clip-text pb-2 text-transparent dark:from-uit-400 dark:to-ai-violet">{t('landingHeroLaunch')}</span>
                </span>
              </h1>
              <p className="relative mt-5 max-w-md text-lg font-medium leading-relaxed text-ink-600 motion-safe:animate-rise [animation-delay:300ms]">
                {t('landingDescription')}
              </p>
            </div>

            {/* ===== CENTER: COLLAGE ===== */}
            <div className="relative hidden justify-center xl:flex">
              <LandingCollage />
            </div>

            {/* ===== RIGHT: AUTH ===== */}
            <div className="relative z-10 flex justify-end lg:sticky lg:top-4">
              <AuthPanel />
            </div>

          </div>
        </div>
      </div>
    </div>
  );
}
