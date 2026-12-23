import { FiCheck, FiGitMerge } from 'react-icons/fi';

// Decorative only: symbolic coding, task and collaboration figures. Hidden from assistive tech.
export default function LandingCollage() {
  return (
    <div aria-hidden className="relative hidden w-full max-w-md select-none xl:block">
      {/* Each card tucks over the bottom of the one above it. */}
      <div className="relative">
        <div className="relative z-0">
          <CodeWindow />
        </div>
        <div className="relative z-10 -mt-6 ml-6">
          <TaskList />
        </div>
        <div className="relative z-20 -mt-5 -ml-3 mr-3">
          <Collaborators />
        </div>
      </div>
    </div>
  );
}

// Each line: [indent, ...segments as (width class, colour class)].
const code: Array<[string, ...Array<[string, string]>]> = [
  ['', ['w-10', 'bg-[#a7a3c2]'], ['w-20', 'bg-[#8faec9]'], ['w-8', 'bg-[#606c80]']],
  ['pl-6', ['w-12', 'bg-[#606c80]'], ['w-10', 'bg-[#91b5a5]'], ['w-14', 'bg-[#606c80]']],
  ['pl-6', ['w-8', 'bg-[#606c80]'], ['w-16', 'bg-[#8faec9]']],
  ['pl-6', ['w-14', 'bg-[#a7a3c2]'], ['w-10', 'bg-[#606c80]']],
];

function CodeWindow() {
  return (
    <div className="overflow-hidden rounded-3xl border border-[#465164] bg-[#232c3a] shadow-[0_16px_32px_-20px_rgba(15,23,42,0.45)] dark:border-[#45464d] dark:bg-[#232429] dark:shadow-[0_16px_32px_-20px_rgba(0,0,0,0.65)]">
      <div className="flex items-center gap-2 border-b border-white/10 px-4 py-3">
        <span className="h-2.5 w-2.5 rounded-full bg-[#ca9394]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#c8b58a]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#91b5a5]" />
      </div>
      <div className="space-y-3 px-5 py-5">
        {code.map(([indent, ...segments], row) => (
          <div key={segments.map(([width]) => width).join('-')} className={`flex items-center gap-2 ${indent}`}>
            {segments.map(([width, tone]) => (
              <span key={`${width}-${tone}`} className={`h-2.5 rounded-full ${width} ${tone}`} />
            ))}
            {row === code.length - 1 ? <span className="h-4 w-1.5 animate-pulse rounded-sm bg-[#8faec9] motion-reduce:animate-none" /> : null}
          </div>
        ))}
      </div>
    </div>
  );
}

const tasks = [
  { id: 'design', width: 'w-32', done: true },
  { id: 'review', width: 'w-24', done: true },
  { id: 'deploy', width: 'w-28', done: false },
];

function TaskList() {
  return (
    <div className="space-y-3 rounded-3xl border border-[#c5d1e1] bg-[#fcfdff] p-5 shadow-[0_18px_36px_-22px_rgba(15,23,42,0.35)] dark:border-[#484b54] dark:bg-[#2b2c31] dark:shadow-[0_18px_36px_-22px_rgba(0,0,0,0.6)]">
      {tasks.map(({ id, width, done }) => (
        <div key={id} className="flex items-center gap-3">
          <span
            className={`flex h-6 w-6 items-center justify-center rounded-lg ${
              done ? 'bg-[#5578a7] text-white' : 'border-2 border-[#b9c8db] dark:border-[#60697a]'
            }`}
          >
            {done ? <FiCheck className="h-4 w-4" /> : null}
          </span>
          <span className={`h-2.5 rounded-full ${width} ${done ? 'bg-[#d9e0e9] dark:bg-[#4a4e59]' : 'bg-[#a7bbd5] dark:bg-[#738ba9]'}`} />
        </div>
      ))}
      <div className="h-1.5 overflow-hidden rounded-full bg-[#e7edf4] dark:bg-[#3b3e47]">
        <div className="h-full w-2/3 rounded-full bg-[#7c9bbf]" />
      </div>
    </div>
  );
}

const people = ['bg-[#9cb8ce]', 'bg-[#a3bdb0]', 'bg-[#b0abc7]'];

function Collaborators() {
  return (
    <div className="flex items-center gap-3 rounded-3xl border border-[#607a9e] bg-[#4a6387] p-4 text-white shadow-[0_14px_28px_-18px_rgba(15,23,42,0.4)] dark:border-[#536780] dark:bg-[#35465e] dark:shadow-[0_14px_28px_-18px_rgba(0,0,0,0.6)]">
      <div className="flex shrink-0 -space-x-2.5">
        {people.map((tone) => (
          <span key={tone} className={`h-8 w-8 rounded-full border-2 border-[#4a6387] dark:border-[#35465e] ${tone}`} />
        ))}
      </div>
      <div className="flex min-w-0 flex-1 items-center gap-2 rounded-2xl rounded-bl-sm bg-white/10 px-3 py-3">
        <FiGitMerge className="h-4 w-4 shrink-0" />
        <span className="h-2 w-16 rounded-full bg-white/70" />
        <span className="h-2 w-10 rounded-full bg-white/40" />
      </div>
    </div>
  );
}
