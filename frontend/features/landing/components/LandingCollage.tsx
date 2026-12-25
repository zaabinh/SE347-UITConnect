'use client';

import { FiCheck, FiGitMerge } from 'react-icons/fi';
import { useI18n } from '@/shared/i18n';

// Decorative only: symbolic coding, task and collaboration figures. Hidden from assistive tech.
export default function LandingCollage() {
  return (
    <div aria-hidden className="relative hidden w-full max-w-[380px] cursor-default select-none xl:block">
      <div className="absolute -inset-10 rounded-full bg-uit-200/50 blur-3xl dark:bg-uit-600/15" />
      {/* Each card tucks over the edge of the one above it without covering its content. */}
      <div className="relative">
        <div className="motion-safe:animate-rise [animation-delay:150ms]">
          <CodeWindow />
        </div>
        <div className="relative z-10 -mt-5 ml-10 motion-safe:animate-rise [animation-delay:300ms]">
          <TaskList />
        </div>
        <div className="relative z-20 -mt-4 -ml-4 mr-8 motion-safe:animate-rise [animation-delay:450ms]">
          <Collaborators />
        </div>
      </div>
    </div>
  );
}

type Token = [text: string, tone?: string];

// The snippet tells the same story as the headline: build, collaborate, launch.
const code: Token[][] = [
  [['const ', 'text-ai-violet'], ['team = '], ['await ', 'text-ai-violet'], ['connect', 'text-ai-cyan'], ['();']],
  [['team']],
  [['  .'], ['build', 'text-ai-cyan'], ['('], ["'idea'", 'text-ai-mint'], [')']],
  [['  .'], ['collaborate', 'text-ai-cyan'], ['()']],
  [['  .'], ['launch', 'text-ai-cyan'], ['();']],
];

function CodeWindow() {
  return (
    <div className="overflow-hidden rounded-3xl bg-gradient-to-br from-[#16213a] to-[#0b1220] pb-5 shadow-float">
      <div className="flex items-center gap-2 px-5 py-4">
        <span className="h-3 w-3 rounded-full bg-rose-400" />
        <span className="h-3 w-3 rounded-full bg-amber-300" />
        <span className="h-3 w-3 rounded-full bg-ai-mint" />
        <span className="ml-3 rounded-lg bg-white/10 px-2.5 py-1 font-mono text-[11px] text-white/70">project.ts</span>
      </div>
      <pre className="px-5 pb-3 text-[12px] leading-6 text-white/80">
        {code.map((tokens, row) => (
          <div key={tokens.map(([text]) => text).join('')} className="flex">
            <span className="mr-4 w-3 shrink-0 text-right text-white/30">{row + 1}</span>
            <span>
              {tokens.map(([text, tone]) => <span key={text} className={tone}>{text}</span>)}
              {row === code.length - 1 ? <span className="ml-1 inline-block h-3.5 w-1.5 translate-y-0.5 rounded-sm bg-ai-cyan motion-safe:animate-pulse" /> : null}
            </span>
          </div>
        ))}
      </pre>
    </div>
  );
}

const tasks = [
  { label: 'landingHeroBuild', done: true },
  { label: 'landingHeroCollaborate', done: true },
  { label: 'landingHeroLaunch', done: false },
] as const;

function TaskList() {
  const { t } = useI18n();
  return (
    <div className="space-y-3 rounded-3xl bg-white p-5 pb-8 shadow-float dark:bg-[#26272d]">
      {tasks.map(({ label, done }) => (
        <div key={label} className="flex items-center gap-3 text-sm font-medium">
          <span className={`flex h-6 w-6 items-center justify-center rounded-lg ${done ? 'bg-uit-600 text-white' : 'bg-uit-200'}`}>
            {done ? <FiCheck className="h-4 w-4" /> : <span className="h-2 w-2 rounded-full bg-uit-600 dark:bg-uit-400" />}
          </span>
          <span className={done ? 'text-ink-500 line-through decoration-ink-300' : 'text-ink-900'}>{t(label)}</span>
        </div>
      ))}
      <div className="h-1.5 overflow-hidden rounded-full bg-uit-100">
        <div className="h-full w-2/3 origin-left rounded-full bg-gradient-to-r from-uit-600 to-ai-cyan motion-safe:animate-fill" />
      </div>
    </div>
  );
}

const people = [
  { initial: 'U', tone: 'bg-ai-cyan' },
  { initial: 'I', tone: 'bg-ai-mint' },
  { initial: 'T', tone: 'bg-ai-violet' },
];

function Collaborators() {
  return (
    <div className="flex items-center gap-4 rounded-3xl bg-gradient-to-br from-uit-600 to-uit-800 p-4 text-white shadow-[0_20px_44px_-14px_rgba(36,87,230,0.55)]">
      <div className="flex shrink-0 -space-x-3">
        {people.map(({ initial, tone }) => (
          <span key={initial} className={`flex h-10 w-10 items-center justify-center rounded-full text-sm font-bold text-uit-900 ring-2 ring-uit-700 ${tone}`}>
            {initial}
          </span>
        ))}
      </div>
      <div className="flex min-w-0 flex-1 items-center gap-2 rounded-2xl rounded-bl-sm bg-white/15 px-3 py-2.5 font-mono text-xs">
        <FiGitMerge className="h-4 w-4 shrink-0" />
        <span className="truncate">feat/launch</span>
      </div>
    </div>
  );
}
