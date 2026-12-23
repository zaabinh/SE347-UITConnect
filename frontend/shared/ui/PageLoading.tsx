export default function PageLoading({ label }: Readonly<{ label: string }>) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100">
      <div className="inline-flex items-center gap-3 rounded-2xl border border-forum-border bg-forum-surface px-5 py-4 text-sm font-medium text-slate-700">
        <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-forum-primary" />
        {label}
      </div>
    </main>
  );
}
