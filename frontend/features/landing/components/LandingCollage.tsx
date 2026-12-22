import { FiCheck, FiGitMerge } from 'react-icons/fi';

// Decorative only: symbolic coding, task and collaboration figures. Hidden from assistive tech.
export default function LandingCollage() {
  return (
    <div aria-hidden className="relative hidden w-full max-w-md select-none lg:block">
      <div className="absolute -inset-8 rounded-full bg-uit-200/40 blur-3xl" />
      {/* Each card tucks over the bottom of the one above it. */}
      <div className="relative">
        <div className="relative z-0">
          <CodeWindow />
        </div>
        <div className="relative z-10 -mt-10 ml-12">
          <TaskList />
        </div>
        <div className="relative z-20 -mt-8 -ml-4 mr-10">
          <Collaborators />
        </div>
      </div>
    </div>
  );
}

// Each line: [indent, ...segments as (width class, colour class)].
const code: Array<[string, ...Array<[string, string]>]> = [
  ['', ['w-10', 'bg-ai-violet'], ['w-20', 'bg-ai-cyan'], ['w-8', 'bg-ink-600']],
  ['pl-6', ['w-12', 'bg-ink-600'], ['w-10', 'bg-ai-mint'], ['w-14', 'bg-ink-600']],
  ['pl-6', ['w-8', 'bg-ink-600'], ['w-16', 'bg-ai-cyan']],
  ['pl-6', ['w-14', 'bg-ai-violet'], ['w-10', 'bg-ink-600']],
];

function CodeWindow() {
  return (
    <div className="overflow-hidden rounded-3xl bg-ink-900 shadow-dashboard ring-1 ring-uit-900/40">
      <div className="flex items-center gap-2 border-b border-white/5 px-4 py-3">
        <span className="h-3 w-3 rounded-full bg-rose-400" />
        <span className="h-3 w-3 rounded-full bg-amber-300" />
        <span className="h-3 w-3 rounded-full bg-ai-mint" />
      </div>
      <div className="space-y-3 px-5 py-5">
        {code.map(([indent, ...segments], row) => (
          <div key={segments.map(([width]) => width).join('-')} className={`flex items-center gap-2 ${indent}`}>
            {segments.map(([width, tone]) => (
              <span key={`${width}-${tone}`} className={`h-2.5 rounded-full ${width} ${tone}`} />
            ))}
            {row === code.length - 1 ? <span className="h-4 w-1.5 animate-pulse rounded-sm bg-ai-cyan" /> : null}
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
    <div className="space-y-3 rounded-3xl bg-white p-5 shadow-card ring-1 ring-uit-100">
      {tasks.map(({ id, width, done }) => (
        <div key={id} className="flex items-center gap-3">
          <span
            className={`flex h-6 w-6 items-center justify-center rounded-lg ${
              done ? 'bg-uit-600 text-white' : 'border-2 border-uit-200'
            }`}
          >
            {done ? <FiCheck className="h-4 w-4" /> : null}
          </span>
          <span className={`h-2.5 rounded-full ${width} ${done ? 'bg-ink-200' : 'bg-uit-300'}`} />
        </div>
      ))}
      <div className="h-1.5 overflow-hidden rounded-full bg-uit-50">
        <div className="h-full w-2/3 rounded-full bg-gradient-to-r from-uit-600 to-ai-cyan" />
      </div>
    </div>
  );
}

const people = ['bg-ai-cyan', 'bg-ai-mint', 'bg-ai-violet'];

function Collaborators() {
  return (
    <div className="flex items-center gap-4 rounded-3xl bg-gradient-to-br from-uit-600 to-uit-800 p-5 text-white shadow-gradient">
      <div className="flex -space-x-3">
        {people.map((tone) => (
          <span key={tone} className={`h-10 w-10 rounded-full ${tone} ring-2 ring-uit-700`} />
        ))}
      </div>
      <div className="flex flex-1 items-center gap-2 rounded-2xl rounded-bl-sm bg-white/15 px-3 py-3">
        <FiGitMerge className="h-4 w-4 shrink-0" />
        <span className="h-2 w-16 rounded-full bg-white/70" />
        <span className="h-2 w-10 rounded-full bg-white/40" />
      </div>
    </div>
  );
}
