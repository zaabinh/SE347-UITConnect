
'use client';

import { useEffect, useState } from 'react';
import Button from '@/components/ui/Button';
import Input from '@/components/ui/Input';
import Sidebar from '@/components/layout/Sidebar';
import Topbar from '@/components/layout/Topbar';
import {
  AccountPreferences,
  AuthSession,
  changePassword,
  getAccountPreferences,
  getAuthSessions,
  revokeAuthSession,
  updateAccountPreferences,
} from '@/lib/accountApi';
import { useAuthGuard } from '@/lib/useAuthGuard';
import { useResponsiveSidebar } from '@/lib/useResponsiveSidebar';

export default function SettingsPage() {
  const { isCheckingAuth, userEmail } = useAuthGuard();
  const {
    isSidebarCollapsed,
    isMobileSidebarOpen,
    setIsSidebarCollapsed,
    setIsMobileSidebarOpen,
  } = useResponsiveSidebar();

  const [searchQuery, setSearchQuery] = useState('');
  const [sessions, setSessions] = useState<AuthSession[]>([]);
  const [preferences, setPreferences] = useState<AccountPreferences>({
    email_notifications: true,
    post_notifications: true,
    recommendation_notifications: true,
  });
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(true);
  const [savingPassword, setSavingPassword] = useState(false);
  const [savingPreferences, setSavingPreferences] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (isCheckingAuth) return;

    void (async () => {
      try {
        const [sessionItems, preferenceItems] = await Promise.all([
          getAuthSessions(),
          getAccountPreferences(),
        ]);

        setSessions(sessionItems);
        setPreferences(preferenceItems);
      } catch {
        setError('Unable to load account settings.');
      } finally {
        setLoading(false);
      }
    })();
  }, [isCheckingAuth]);

  if (isCheckingAuth) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-100">
        <div className="inline-flex items-center gap-3 rounded-2xl bg-white px-5 py-4 text-sm font-medium text-slate-700 shadow-card">
          <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-forum-primary" />
          <span>Loading settings...</span>
        </div>
      </main>
    );
  }

  const sidebarOffsetClass = isSidebarCollapsed ? 'md:ml-16' : 'md:ml-60';

  return (
    <main className="min-h-screen bg-slate-100">
      <Sidebar
        isCollapsed={isSidebarCollapsed}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
        onToggleCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
      />

      <Topbar
        isSidebarCollapsed={isSidebarCollapsed}
        onOpenMobileSidebar={() => setIsMobileSidebarOpen(true)}
        userEmail={userEmail}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
      />

      <div className={`px-4 py-6 transition-all duration-200 ${sidebarOffsetClass}`}>
        <div className="mx-auto max-w-4xl rounded-3xl bg-white p-8 shadow-card">
          <h1 className="text-3xl font-bold text-slate-900">
            Account & Settings
          </h1>

          <p className="mt-2 text-sm text-slate-600">
            Manage password, active sessions, and notification preferences.
          </p>

          {loading ? (
            <p className="mt-6 text-sm text-slate-500">
              Loading account settings...
            </p>
          ) : (
            <div className="mt-8 grid gap-6 lg:grid-cols-2">
              <section className="rounded-2xl border border-slate-200 p-5">
                <h2 className="text-lg font-semibold text-slate-900">
                  Change password
                </h2>

                <div className="mt-4 space-y-3">
                  <Input
                    id="current-password"
                    label="Current password"
                    type="password"
                    value={currentPassword}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                  />

                  <Input
                    id="new-password"
                    label="New password"
                    type="password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                  />

                  <Input
                    id="confirm-password"
                    label="Confirm new password"
                    type="password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                  />

                  <Button
                    type="button"
                    className="w-full"
                    disabled={savingPassword}
                    onClick={async () => {
                      setError('');
                      setMessage('');

                      if (
                        newPassword.length < 6 ||
                        newPassword !== confirmPassword
                      ) {
                        setError(
                          'New password must be at least 6 characters and match confirmation.',
                        );
                        return;
                      }

                      setSavingPassword(true);

                      try {
                        const result = await changePassword(
                          currentPassword,
                          newPassword,
                        );

                        setMessage(result.message);
                        setCurrentPassword('');
                        setNewPassword('');
                        setConfirmPassword('');
                      } catch (err: any) {
                        setError(
                          err?.response?.data?.detail ||
                            'Unable to change password.',
                        );
                      } finally {
                        setSavingPassword(false);
                      }
                    }}
                  >
                    {savingPassword ? 'Changing...' : 'Change password'}
                  </Button>
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 p-5">
                <h2 className="text-lg font-semibold text-slate-900">
                  Active sessions
                </h2>

                <div className="mt-4 space-y-3">
                  {sessions.length === 0 ? (
                    <p className="text-sm text-slate-500">
                      No active sessions.
                    </p>
                  ) : null}

                  {sessions.map((session) => (
                    <div
                      key={session.id}
                      className="rounded-xl bg-slate-50 p-3"
                    >
                      <p className="text-sm font-medium text-slate-800">
                        {session.user_agent || 'Unknown device'}
                      </p>

                      <p className="mt-1 text-xs text-slate-500">
                        {session.ip_address || 'Unknown IP'} ·{' '}
                        {session.is_current
                          ? 'Current session'
                          : 'Other session'}
                      </p>

                      {!session.is_current ? (
                        <button
                          type="button"
                          className="mt-2 text-xs font-semibold text-rose-600"
                          onClick={async () => {
                            setError('');
                            setMessage('');

                            try {
                              await revokeAuthSession(session.id);
                              setSessions((items) =>
                                items.filter((item) => item.id !== session.id),
                              );
                              setMessage('Session revoked successfully.');
                            } catch (err: any) {
                              setError(
                                err?.response?.data?.detail ||
                                  'Unable to revoke session.',
                              );
                            }
                          }}
                        >
                          Revoke
                        </button>
                      ) : null}
                    </div>
                  ))}
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 p-5 lg:col-span-2">
                <h2 className="text-lg font-semibold text-slate-900">
                  Notification preferences
                </h2>

                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  {(
                    [
                      ['email_notifications', 'Email notifications'],
                      ['post_notifications', 'Post notifications'],
                      [
                        'recommendation_notifications',
                        'Recommendation notifications',
                      ],
                    ] as const
                  ).map(([key, label]) => (
                    <label
                      key={key}
                      className="flex items-center gap-3 rounded-xl bg-slate-50 px-3 py-3 text-sm text-slate-700"
                    >
                      <input
                        type="checkbox"
                        checked={preferences[key]}
                        onChange={(e) =>
                          setPreferences((current) => ({
                            ...current,
                            [key]: e.target.checked,
                          }))
                        }
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>

                <Button
                  type="button"
                  className="mt-4"
                  disabled={savingPreferences}
                  onClick={async () => {
                    setError('');
                    setMessage('');
                    setSavingPreferences(true);

                    try {
                      const updated =
                        await updateAccountPreferences(preferences);

                      setPreferences(updated);
                      setMessage('Preferences saved successfully.');
                    } catch (err: any) {
                      setError(
                        err?.response?.data?.detail ||
                          'Unable to save preferences.',
                      );
                    } finally {
                      setSavingPreferences(false);
                    }
                  }}
                >
                  {savingPreferences ? 'Saving...' : 'Save preferences'}
                </Button>
              </section>
            </div>
          )}

          {message ? (
            <p className="mt-5 rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
              {message}
            </p>
          ) : null}

          {error ? (
            <p className="mt-5 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">
              {error}
            </p>
          ) : null}
        </div>
      </div>
    </main>
  );
}
