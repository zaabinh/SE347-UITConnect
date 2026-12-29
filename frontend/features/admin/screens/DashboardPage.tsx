'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import DashboardLayout from '@/features/admin/components/DashboardLayout';
import AiModerationPanel from '@/features/ai/AiModerationPanel';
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
import Modal from '@/shared/ui/Modal';
import Skeleton from '@/shared/ui/Skeleton';
import { useI18n } from '@/shared/i18n';
import { useRealtime } from '@/shared/realtime/useRealtime';

// API values -> translation keys; unknown values are shown as-is.
const valueKeys = {
  active: 'statusActive', banned: 'statusBanned', deleted: 'statusDeleted', pending: 'statusPending',
  reviewed: 'statusReviewed', dismissed: 'statusDismissed', resolved: 'statusResolved', rejected: 'statusRejected',
  spam: 'reportSpam', harassment: 'reportHarassment', hate_speech: 'reportHate', violence: 'reportViolence',
  misinformation: 'reportMisinformation', other: 'reportOther',
} as const;

// Decisions whose reason is shown to the affected user.
type ReasonedDecision = { kind: 'reject'; post: PendingPost } | { kind: 'ban'; user: AdminUser };

const MAX_REASON_LENGTH = 1000;

const reportStatusClasses: Record<AdminReport['status'], string> = {
  pending: 'bg-amber-100 text-amber-700',
  resolved: 'bg-emerald-100 text-emerald-700',
  dismissed: 'bg-slate-100 text-slate-600',
  reviewed: 'bg-blue-100 text-blue-700',
};

const aiModerationEnabled = process.env.NEXT_PUBLIC_AI_MODERATION_ENABLED === 'true';

export default function DashboardPage() {
  return (
    <DashboardLayout>
      <AdminOperations />
    </DashboardLayout>
  );
}

function AdminOperations() {
  const { t } = useI18n();
  const valueLabel = (value: string) => {
    const key = valueKeys[value.toLowerCase() as keyof typeof valueKeys];
    return key ? t(key) : value;
  };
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
  const [decision, setDecision] = useState<ReasonedDecision | null>(null);
  const [reason, setReason] = useState('');
  const request = useRef(0);
  const [error, setError] = useState<'' | 'adminLoadFailed' | 'adminSaveFailed'>('');

  const loadData = useCallback(async (silent = false) => {
    // A silent reload yields to one the admin started and never disables the form.
    const current = silent ? request.current : ++request.current;
    if (!silent) {
      setLoading(true);
      setError('');
    }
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
    } catch (loadError) {
      if (current !== request.current) return;
      if (silent) throw loadError;
      setOverview(null);
      setError('adminLoadFailed');
    } finally {
      if (!silent && current === request.current) setLoading(false);
    }
  }, [usersPage, reportsPage, postsPage, filters]);

  useRealtime('admin:moderation', {
    delay: 1000,
    jitter: 1000,
    refresh: () => loadData(true),
    onEvent: ({ type }) => type !== 'moderation.queue_changed' && type !== 'sync',
  });

  const saveChange = async (action: () => Promise<unknown>) => {
    if (saving || loading) return false;
    setSaving(true);
    setError('');
    try {
      await action();
      await loadData();
      return true;
    } catch {
      setError('adminSaveFailed');
      return false;
    } finally {
      setSaving(false);
    }
  };

  const openDecision = (next: ReasonedDecision) => {
    setReason('');
    setError('');
    setDecision(next);
  };

  const confirmDecision = async () => {
    if (!decision) return;
    const text = reason.trim();
    const saved = await saveChange(() => (decision.kind === 'reject'
      ? rejectPost(decision.post.id, text)
      : banUser(decision.user.id, text)));
    // On failure the dialog stays open so the typed reason is not lost.
    if (saved) setDecision(null);
  };

  const getDefaultReportAction = (report: AdminReport): ReportModerationAction => (report.comment_id ? 'hide_comment' : 'hide_post');

  const getReportActionOptions = (report: AdminReport): Array<{ value: ReportModerationAction; label: string }> =>
    report.comment_id
      ? [
          { value: 'hide_comment', label: t('adminHideComment') },
          { value: 'ban_author', label: t('adminBanAuthor') },
          { value: 'hide_comment_and_ban_author', label: t('adminHideCommentBan') },
        ]
      : [
          { value: 'hide_post', label: t('adminHidePost') },
          { value: 'ban_author', label: t('adminBanAuthor') },
          { value: 'hide_post_and_ban_author', label: t('adminHidePostBan') },
        ];

  useEffect(() => {
    void loadData();
  }, [loadData]);

  return (
    <>
      <section className="dashboard-card p-6">
        <h1 className="text-2xl font-semibold text-ink-900">{t('adminTitle')}</h1>
        {error && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-600">
            {t(error)} <button type="button" className="underline" onClick={() => void loadData()}>{t('retry')}</button>
          </p>
        )}
        {loading && <output>{t('adminLoadingData')}</output>}
        {saving && <output>{t('saving')}</output>}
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
            <Stat title={t('adminUsersWeek')} value={overview.users_week} />
            <Stat title={t('adminPostsWeek')} value={overview.posts_week} />
            <Stat title={t('adminCommentsWeek')} value={overview.comments_week} />
            <Stat title={t('adminReportsPending')} value={overview.pending_reports} />
            <Stat title={t('adminPostsPending')} value={overview.pending_posts} />
          </div>

          <section className="dashboard-card p-6">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-lg font-semibold text-ink-900">{t('adminUsers')}</h2>
              <input
                value={usersSearch}
                onChange={(e) => setUsersSearch(e.target.value)}
                placeholder={t('adminSearchUsers')}
                className="rounded-xl field px-3 py-2 text-sm"
              />
              <select value={usersStatus} onChange={(e) => setUsersStatus(e.target.value)} className="rounded-xl field px-3 py-2 text-sm">
                <option value="">{t('adminAllStatus')}</option>
                <option value="active">{t('statusActive')}</option>
                <option value="banned">{t('statusBanned')}</option>
                <option value="deleted">{t('statusDeleted')}</option>
              </select>
              <button onClick={() => { setUsersPage(1); setFilters({ ...filters, usersSearch, usersStatus }); }} className="rounded-xl bg-uit-600 px-3 py-2 text-sm font-semibold text-white">{t('adminApply')}</button>
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="py-2">{t('adminUsername')}</th>
                    <th>{t('adminEmail')}</th>
                    <th>{t('adminStatus')}</th>
                    <th>{t('adminAction')}</th>
                  </tr>
                </thead>
                <tbody>
                  {!users.length && <tr><td colSpan={4}>{t('adminNoUsers')}</td></tr>}
                  {users.map((user) => (
                    <tr key={user.id} className="odd:bg-uit-50/60">
                      <td className="py-2">{user.username || '-'}</td>
                      <td>{user.email}</td>
                      <td>{valueLabel(user.status)}</td>
                      <td>
                        {user.status.toLowerCase() === 'banned' ? (
                          <button
                            onClick={() => saveChange(() => unbanUser(user.id))}
                            className="rounded-lg bg-emerald-600 px-2 py-1 text-xs text-white"
                          >
                            {t('adminUnban')}
                          </button>
                        ) : (
                          <button
                            onClick={() => openDecision({ kind: 'ban', user })}
                            className="rounded-lg bg-rose-600 px-2 py-1 text-xs text-white"
                          >
                            {t('adminBan')}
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
              <h2 className="text-lg font-semibold text-ink-900">{t('adminReports')}</h2>
              <select value={reportsStatus} onChange={(e) => setReportsStatus(e.target.value)} className="rounded-xl field px-3 py-2 text-sm">
                <option value="">{t('adminAllStatus')}</option>
                <option value="pending">{t('statusPending')}</option>
                <option value="reviewed">{t('statusReviewed')}</option>
                <option value="dismissed">{t('statusDismissed')}</option>
                <option value="resolved">{t('statusResolved')}</option>
              </select>
              <button onClick={() => { setReportsPage(1); setFilters({ ...filters, reportsStatus }); }} className="rounded-xl bg-uit-600 px-3 py-2 text-sm font-semibold text-white">{t('adminApply')}</button>
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="py-2">ID</th>
                    <th>{t('adminTarget')}</th>
                    <th>{t('adminReason')}</th>
                    <th>{t('adminDetails')}</th>
                    <th>{t('adminStatus')}</th>
                    <th>{t('adminAction')}</th>
                  </tr>
                </thead>
                <tbody>
                  {!reports.length && <tr><td colSpan={6}>{t('adminNoReports')}</td></tr>}
                  {reports.map((report) => (
                    <tr key={report.id} className="odd:bg-uit-50/60">
                      <td className="py-2">#{report.id}</td>
                      <td>{report.comment_id ? `${t('adminTargetComment')} ${report.comment_id}` : `${t('adminTargetPost')} ${report.post_id}`}</td>
                      <td>{valueLabel(report.reason)}</td>
                      <td className="max-w-xs truncate text-slate-600" title={report.details || ''}>{report.details || '-'}</td>
                      <td>
                        <span
                          className={`rounded-lg px-2 py-1 text-xs font-semibold ${reportStatusClasses[report.status] ?? reportStatusClasses.reviewed}`}
                        >
                          {valueLabel(report.status)}
                        </span>
                      </td>
                      <td className="min-w-[320px]">
                        {report.status === 'resolved' || report.status === 'dismissed' ? (
                          <span className="text-xs text-slate-400">{t('adminClosed')}</span>
                        ) : (
                          <div className="flex flex-wrap items-center gap-2">
                            <select
                              value={reportActions[report.id] || getDefaultReportAction(report)}
                              onChange={(event) => setReportActions((prev) => ({ ...prev, [report.id]: event.target.value as ReportModerationAction }))}
                              className="rounded-lg bg-uit-100/70 hover:bg-uit-200 px-2 py-1 text-xs"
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
                              {t('adminResolve')}
                            </button>
                            <button onClick={() => saveChange(() => moderateReport(report.id, 'reviewed'))} className="rounded-lg bg-blue-600 px-2 py-1 text-xs text-white">{t('adminMarkReviewed')}</button>
                            <button onClick={() => saveChange(() => moderateReport(report.id, 'dismissed'))} className="rounded-lg bg-slate-500 px-2 py-1 text-xs text-white">{t('adminDismiss')}</button>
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
            <h2 className="text-lg font-semibold text-ink-900">{t('adminPendingPosts')}</h2>
            {aiModerationEnabled && <p className="mt-2 text-xs leading-5 text-slate-600">{t('aiModerationPrivacy')}</p>}
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="py-2">{t('adminPostId')}</th>
                    <th>{t('adminPostTitle')}</th>
                    <th>{t('adminNewTags')}</th>
                    <th>{t('adminStatus')}</th>
                    <th>{t('adminAction')}</th>
                  </tr>
                </thead>
                <tbody>
                  {!pendingPosts.length && <tr><td colSpan={5}>{t('adminNoPendingPosts')}</td></tr>}
                  {pendingPosts.map((post) => (
                    <tr key={post.id} className="odd:bg-uit-50/60">
                      <td className="py-2">#{post.id}</td>
                      <td>
                        {post.title}
                        {aiModerationEnabled && <AiModerationPanel postId={post.id} />}
                      </td>
                      <td>
                        {post.requested_new_tags?.length ? (
                          <span className="rounded-lg bg-amber-100 px-2 py-1 text-xs font-semibold text-amber-700">
                            {post.requested_new_tags.join(', ')}
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400">-</span>
                        )}
                      </td>
                      <td>{valueLabel(post.status)}</td>
                      <td className="space-x-2">
                        <button onClick={() => saveChange(() => approvePost(post.id))} className="rounded-lg bg-emerald-600 px-2 py-1 text-xs text-white">{t('adminApprove')}</button>
                        <button onClick={() => openDecision({ kind: 'reject', post })} className="rounded-lg bg-rose-600 px-2 py-1 text-xs text-white">{t('adminReject')}</button>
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
      <Modal
        open={decision !== null}
        title={t(decision?.kind === 'ban' ? 'adminBanTitle' : 'adminRejectTitle')}
        description={decision?.kind === 'ban' ? decision.user.username || decision.user.email : decision?.post.title ?? ''}
        confirmLabel={t(decision?.kind === 'ban' ? 'adminBan' : 'adminReject')}
        confirmDisabled={saving || loading || (decision?.kind === 'reject' && !reason.trim())}
        onConfirm={() => void confirmDecision()}
        onCancel={() => { if (!saving) setDecision(null); }}
      >
        <label className="mt-4 block text-sm font-semibold text-ink-900">
          {t('adminReason')}
          <textarea
            autoFocus
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            maxLength={MAX_REASON_LENGTH}
            rows={4}
            className="field mt-2 w-full rounded-xl px-3 py-2 text-sm font-normal"
          />
        </label>
        <p className="mt-1 text-xs text-slate-500">{t(decision?.kind === 'ban' ? 'adminBanHint' : 'adminRejectHint')}</p>
        {error && <p role="alert" className="mt-3 text-sm text-red-600">{t(error)}</p>}
      </Modal>
    </>
  );
}

function Stat({ title, value }: Readonly<{ title: string; value: number }>) {
  return (
    <article className="rounded-2xl shadow-card bg-forum-surface/80 p-4">
      <p className="text-xs uppercase tracking-[0.2em] text-ink-400">{title}</p>
      <p className="mt-2 text-2xl font-semibold text-ink-900">{value}</p>
    </article>
  );
}

function Pager({ page, total, onPrev, onNext }: Readonly<{ page: number; total: number; onPrev: () => void; onNext: () => void }>) {
  const { t } = useI18n();
  return (
    <div className="mt-4 flex items-center gap-2">
      <button disabled={page <= 1} onClick={onPrev} className="rounded-lg bg-uit-100/70 hover:bg-uit-200 px-2 py-1 text-xs">{t('adminPrev')}</button>
      <span className="text-xs text-ink-600">{t('adminPage')} {page}</span>
      <button disabled={page >= total} onClick={onNext} className="rounded-lg bg-uit-100/70 hover:bg-uit-200 px-2 py-1 text-xs">{t('adminNext')}</button>
    </div>
  );
}
