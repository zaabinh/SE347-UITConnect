'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import DashboardLayout from '@/features/admin/components/DashboardLayout';
import {
  AdminOverview,
  AdminReport,
  AdminUser,
  PendingPost,
  ReportModerationAction,
  approvePost,
  banUser,
  getAdminOverview,
  getAdminReports,
  getAdminUsers,
  getPendingPosts,
  moderateReport,
  rejectPost,
  unbanUser,
} from '@/features/admin/api';
import Skeleton from '@/shared/ui/Skeleton';

const reportStatusClasses: Record<AdminReport['status'], string> = {
  pending: 'bg-amber-100 text-amber-700',
  resolved: 'bg-emerald-100 text-emerald-700',
  dismissed: 'bg-slate-100 text-slate-600',
  reviewed: 'bg-blue-100 text-blue-700',
};

export default function DashboardPage() {
  return (
    <DashboardLayout>
      <AdminOperations />
    </DashboardLayout>
  );
}

function AdminOperations() {
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [reports, setReports] = useState<AdminReport[]>([]);
  const [pendingPosts, setPendingPosts] = useState<PendingPost[]>([]);
  const [usersPage, setUsersPage] = useState(1);
  const [reportsPage, setReportsPage] = useState(1);
  const [postsPage, setPostsPage] = useState(1);
  const [usersSearch, setUsersSearch] = useState('');
  const [usersStatus, setUsersStatus] = useState('');
  const [reportsStatus, setReportsStatus] = useState('');
  const [filters, setFilters] = useState({ usersSearch, usersStatus, reportsStatus });
  const [reportActions, setReportActions] = useState<Record<number, ReportModerationAction>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [pages, setPages] = useState({ users: 0, reports: 0, posts: 0 });
  const request = useRef(0);
  const [error, setError] = useState('');

  const loadData = useCallback(async () => {
    const current = ++request.current;
    setLoading(true);
    setError('');
    try {
      const [overviewData, usersData, reportsData, postsData] = await Promise.all([
        getAdminOverview(),
        getAdminUsers({ page: usersPage, pageSize: 10, search: filters.usersSearch, statusFilter: filters.usersStatus as '' | 'active' | 'banned' | 'deleted' }),
        getAdminReports({ page: reportsPage, pageSize: 10, statusFilter: filters.reportsStatus as '' | 'pending' | 'reviewed' | 'dismissed' | 'resolved' }),
        getPendingPosts({ page: postsPage, pageSize: 10 }),
      ]);
      if (current !== request.current) return;
      setPages({ users: usersData.meta.total_pages, reports: reportsData.meta.total_pages, posts: postsData.meta.total_pages });
      setOverview(overviewData);
      setUsers(usersData.items);
      setReports(reportsData.items);
      setPendingPosts(postsData.items);
    } catch {
      if (current !== request.current) return;
      setOverview(null);
      setError('Cannot load admin data.');
    } finally {
      if (current === request.current) setLoading(false);
    }
  }, [usersPage, reportsPage, postsPage, filters]);

  const saveChange = async (action: () => Promise<unknown>) => {
    if (saving || loading) return;
    setSaving(true);
    setError('');
    try {
      await action();
      await loadData();
    } catch {
      setError('Could not save the change. Refresh the data and try again.');
    } finally {
      setSaving(false);
    }
  };

  const getDefaultReportAction = (report: AdminReport): ReportModerationAction => (report.comment_id ? 'hide_comment' : 'hide_post');

  const getReportActionOptions = (report: AdminReport): Array<{ value: ReportModerationAction; label: string }> =>
    report.comment_id
      ? [
          { value: 'hide_comment', label: 'Hide comment' },
          { value: 'ban_author', label: 'Ban author' },
          { value: 'hide_comment_and_ban_author', label: 'Hide comment + ban author' },
        ]
      : [
          { value: 'hide_post', label: 'Hide post' },
          { value: 'ban_author', label: 'Ban author' },
          { value: 'hide_post_and_ban_author', label: 'Hide post + ban author' },
        ];

  useEffect(() => {
    void loadData();
  }, [loadData]);

  return (
    <>
      <section className="dashboard-card p-6">
        <h1 className="text-2xl font-semibold text-ink-900">Admin Operations</h1>
        {error && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-600">
            {error} <button type="button" className="underline" onClick={() => void loadData()}>Retry</button>
          </p>
        )}
        {loading && <output>Loading admin data...</output>}
        {saving && <output>Saving...</output>}
      </section>
      {!overview && loading && (
        <div aria-hidden="true" className="space-y-6">
          <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
            {[1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-24" />)}
          </div>
          {[1, 2, 3].map((i) => <Skeleton key={i} className="h-64" />)}
        </div>
      )}
      {overview && (
        <fieldset className="min-w-0 space-y-6" disabled={saving || loading}>
          <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
            <Stat title="Users (7d)" value={overview.users_week} />
            <Stat title="Posts (7d)" value={overview.posts_week} />
            <Stat title="Comments (7d)" value={overview.comments_week} />
            <Stat title="Reports pending" value={overview.pending_reports} />
            <Stat title="Posts pending" value={overview.pending_posts} />
          </div>

          <section className="dashboard-card p-6">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-lg font-semibold text-ink-900">Users</h2>
              <input
                value={usersSearch}
                onChange={(e) => setUsersSearch(e.target.value)}
                placeholder="Search username/email"
                className="rounded-xl border border-slate-200 px-3 py-2 text-sm"
              />
              <select value={usersStatus} onChange={(e) => setUsersStatus(e.target.value)} className="rounded-xl border border-slate-200 px-3 py-2 text-sm">
                <option value="">All status</option>
                <option value="active">Active</option>
                <option value="banned">Banned</option>
                <option value="deleted">Deleted</option>
              </select>
              <button onClick={() => { setUsersPage(1); setFilters({ ...filters, usersSearch, usersStatus }); }} className="rounded-xl bg-uit-600 px-3 py-2 text-sm font-semibold text-white">Apply</button>
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="py-2">Username</th>
                    <th>Email</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {!users.length && <tr><td colSpan={4}>No users found.</td></tr>}
                  {users.map((user) => (
                    <tr key={user.id} className="border-t border-slate-100">
                      <td className="py-2">{user.username || '-'}</td>
                      <td>{user.email}</td>
                      <td>{user.status}</td>
                      <td>
                        {user.status.toLowerCase() === 'banned' ? (
                          <button
                            onClick={() => saveChange(() => unbanUser(user.id))}
                            className="rounded-lg bg-emerald-600 px-2 py-1 text-xs text-white"
                          >
                            Unban
                          </button>
                        ) : (
                          <button
                            onClick={() => saveChange(() => banUser(user.id))}
                            className="rounded-lg bg-rose-600 px-2 py-1 text-xs text-white"
                          >
                            Ban
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={usersPage} total={pages.users} onPrev={() => setUsersPage((p) => Math.max(1, p - 1))} onNext={() => setUsersPage((p) => p + 1)} />
          </section>

          <section className="dashboard-card p-6">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-lg font-semibold text-ink-900">Reports</h2>
              <select value={reportsStatus} onChange={(e) => setReportsStatus(e.target.value)} className="rounded-xl border border-slate-200 px-3 py-2 text-sm">
                <option value="">All status</option>
                <option value="pending">Pending</option>
                <option value="reviewed">Reviewed</option>
                <option value="dismissed">Dismissed</option>
                <option value="resolved">Resolved</option>
              </select>
              <button onClick={() => { setReportsPage(1); setFilters({ ...filters, reportsStatus }); }} className="rounded-xl bg-uit-600 px-3 py-2 text-sm font-semibold text-white">Apply</button>
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="py-2">ID</th>
                    <th>Target</th>
                    <th>Reason</th>
                    <th>Details</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {!reports.length && <tr><td colSpan={6}>No reports found.</td></tr>}
                  {reports.map((report) => (
                    <tr key={report.id} className="border-t border-slate-100">
                      <td className="py-2">#{report.id}</td>
                      <td>{report.comment_id ? `Comment ${report.comment_id}` : `Post ${report.post_id}`}</td>
                      <td>{report.reason}</td>
                      <td className="max-w-xs truncate text-slate-600" title={report.details || ''}>{report.details || '-'}</td>
                      <td>
                        <span
                          className={`rounded-lg px-2 py-1 text-xs font-semibold ${reportStatusClasses[report.status] ?? reportStatusClasses.reviewed}`}
                        >
                          {report.status}
                        </span>
                      </td>
                      <td className="min-w-[320px]">
                        {report.status === 'resolved' || report.status === 'dismissed' ? (
                          <span className="text-xs text-slate-400">Closed</span>
                        ) : (
                          <div className="flex flex-wrap items-center gap-2">
                            <select
                              value={reportActions[report.id] || getDefaultReportAction(report)}
                              onChange={(event) => setReportActions((prev) => ({ ...prev, [report.id]: event.target.value as ReportModerationAction }))}
                              className="rounded-lg border border-slate-200 px-2 py-1 text-xs"
                            >
                              {getReportActionOptions(report).map((option) => (
                                <option key={option.value} value={option.value}>
                                  {option.label}
                                </option>
                              ))}
                            </select>
                            <button
                              onClick={() => saveChange(() => moderateReport(report.id, {
                                status: 'resolved',
                                action: reportActions[report.id] || getDefaultReportAction(report),
                              }))}
                              className="rounded-lg bg-emerald-600 px-2 py-1 text-xs text-white"
                            >
                              Resolve
                            </button>
                            <button onClick={() => saveChange(() => moderateReport(report.id, 'reviewed'))} className="rounded-lg bg-blue-600 px-2 py-1 text-xs text-white">Reviewed</button>
                            <button onClick={() => saveChange(() => moderateReport(report.id, 'dismissed'))} className="rounded-lg bg-slate-500 px-2 py-1 text-xs text-white">Dismiss</button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={reportsPage} total={pages.reports} onPrev={() => setReportsPage((p) => Math.max(1, p - 1))} onNext={() => setReportsPage((p) => p + 1)} />
          </section>

          <section className="dashboard-card p-6">
            <h2 className="text-lg font-semibold text-ink-900">Pending Post Moderation</h2>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="py-2">Post ID</th>
                    <th>Title</th>
                    <th>New tags</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {!pendingPosts.length && <tr><td colSpan={5}>No pending posts.</td></tr>}
                  {pendingPosts.map((post) => (
                    <tr key={post.id} className="border-t border-slate-100">
                      <td className="py-2">#{post.id}</td>
                      <td>{post.title}</td>
                      <td>
                        {post.requested_new_tags?.length ? (
                          <span className="rounded-lg bg-amber-100 px-2 py-1 text-xs font-semibold text-amber-700">
                            {post.requested_new_tags.join(', ')}
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400">-</span>
                        )}
                      </td>
                      <td>{post.status}</td>
                      <td className="space-x-2">
                        <button onClick={() => saveChange(() => approvePost(post.id))} className="rounded-lg bg-emerald-600 px-2 py-1 text-xs text-white">Approve</button>
                        <button onClick={() => saveChange(() => rejectPost(post.id))} className="rounded-lg bg-rose-600 px-2 py-1 text-xs text-white">Reject</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={postsPage} total={pages.posts} onPrev={() => setPostsPage((p) => Math.max(1, p - 1))} onNext={() => setPostsPage((p) => p + 1)} />
          </section>
        </fieldset>
      )}
    </>
  );
}

function Stat({ title, value }: Readonly<{ title: string; value: number }>) {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white/80 p-4">
      <p className="text-xs uppercase tracking-[0.2em] text-ink-400">{title}</p>
      <p className="mt-2 text-2xl font-semibold text-ink-900">{value}</p>
    </article>
  );
}

function Pager({ page, total, onPrev, onNext }: Readonly<{ page: number; total: number; onPrev: () => void; onNext: () => void }>) {
  return (
    <div className="mt-4 flex items-center gap-2">
      <button disabled={page <= 1} onClick={onPrev} className="rounded-lg border border-slate-200 px-2 py-1 text-xs">Prev</button>
      <span className="text-xs text-ink-600">Page {page}</span>
      <button disabled={page >= total} onClick={onNext} className="rounded-lg border border-slate-200 px-2 py-1 text-xs">Next</button>
    </div>
  );
}
