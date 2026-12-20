'use client';

import { useEffect, useState } from 'react';
import { FiBell, FiTrash2 } from 'react-icons/fi';
import { useI18n } from '@/shared/i18n';
import { deleteReadNotification, getMyNotifications, markNotificationRead, NotificationItem } from '@/features/notifications/api';

function formatNotificationTime(value: string, locale: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '';
  }

  return new Intl.DateTimeFormat(locale === 'vi' ? 'vi-VN' : 'en-US', {
    dateStyle: 'short',
    timeStyle: 'short',
  }).format(date);
}

type NotificationMenuProps = {
  isNotificationOpen: boolean;
  onToggle: () => void;
};

export default function NotificationMenu({ isNotificationOpen, onToggle }: Readonly<NotificationMenuProps>) {
  const { locale, t } = useI18n();
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [isLoadingNotifications, setIsLoadingNotifications] = useState(false);
  const [notificationError, setNotificationError] = useState('');
  const [retry, setRetry] = useState(0);
  const showNotifications = !isLoadingNotifications && !notificationError;
  const unreadCount = notifications.filter((notification) => !notification.is_read).length;

  useEffect(() => {
    if (!isNotificationOpen) {
      return;
    }

    let cancelled = false;
    setIsLoadingNotifications(true);
    setNotificationError('');

    getMyNotifications()
      .then((items) => {
        if (!cancelled) {
          setNotifications(items);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setNotificationError(t('topbarNotificationsError'));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsLoadingNotifications(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [isNotificationOpen, retry, t]);

  const handleNotificationClick = async (notification: NotificationItem) => {
    if (notification.is_read) {
      return;
    }

    try {
      const updatedNotification = await markNotificationRead(notification.id);
      setNotifications((items) => items.map((item) => (item.id === notification.id ? updatedNotification : item)));
    } catch {
      setNotificationError(t('actionFailed'));
    }
  };

  const handleDeleteNotification = async (notificationId: number) => {
    try {
      await deleteReadNotification(notificationId);
      setNotifications((items) => items.filter((item) => item.id !== notificationId));
    } catch {
      setNotificationError(t('actionFailed'));
    }
  };

  const badgeCount = unreadCount > 9 ? '9+' : unreadCount;
  return (
    <div className="sm:relative">
      <button
        type="button"
        className="relative flex h-11 w-11 items-center justify-center rounded-2xl border border-slate-200/80 bg-white text-ink-600 transition-all duration-200 hover:border-uit-300 hover:text-uit-700"
        aria-label={t('topbarNotifications')}
        onClick={onToggle}
      >
        <FiBell className="h-5 w-5" />
        {unreadCount > 0 && (
          <span className="absolute right-1.5 top-1.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-ai-mint px-1 text-[10px] font-bold text-ink-900">
            {badgeCount}
          </span>
        )}
      </button>
      {isNotificationOpen && (
        <div className="absolute right-4 top-[4.25rem] z-10 max-h-[calc(100dvh-5rem)] w-[22rem] max-w-[calc(100vw-2rem)] overflow-y-auto sm:right-0 sm:top-14 rounded-[24px] border border-slate-200/80 bg-white p-2 shadow-dashboard">
          <div className="flex items-center justify-between px-3 py-2">
            <p className="text-sm font-semibold text-ink-900">{t('topbarNotifications')}</p>
            {unreadCount > 0 && <span className="rounded-full bg-uit-50 px-2 py-0.5 text-xs font-semibold text-uit-700">{unreadCount}</span>}
          </div>

          {isLoadingNotifications && <p className="px-3 py-6 text-sm text-ink-500">{t('topbarNotificationsLoading')}</p>}
          {!isLoadingNotifications && notificationError && (
            <p role="alert" className="px-3 py-6 text-sm text-rose-500">
              {notificationError}
              <button type="button" className="ml-2 underline" onClick={() => setRetry((n) => n + 1)}>{t('retry')}</button>
            </p>
          )}
          {showNotifications && notifications.length === 0 && (
            <p className="px-3 py-6 text-sm text-ink-500">{t('topbarNotificationsEmpty')}</p>
          )}

          {showNotifications && notifications.length > 0 && (
            <div className="max-h-[24rem] overflow-y-auto pr-1">
              {notifications.map((notification) => (
                <div
                  key={notification.id}
                  className={`flex w-full items-start gap-2 rounded-2xl px-3 py-3 text-left transition-all duration-200 hover:bg-uit-50 ${
                    notification.is_read ? 'text-ink-600' : 'bg-slate-50 text-ink-900'
                  }`}
                >
                  {!notification.is_read ? <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-ai-mint" /> : <span className="w-2 shrink-0" />}
                  <button type="button" disabled={notification.is_read} className="min-w-0 flex-1 text-left disabled:cursor-default" onClick={() => handleNotificationClick(notification)}>
                    <span className="block">
                      <span className="block text-sm font-semibold">{notification.title}</span>
                      {notification.message ? <span className="mt-1 block text-xs leading-5 text-ink-500">{notification.message}</span> : null}
                      <span className="mt-1 block text-[11px] font-medium text-ink-400">{formatNotificationTime(notification.created_at, locale)}</span>
                    </span>
                  </button>
                  {notification.is_read ? (
                    <button
                      type="button"
                      className="mt-0.5 shrink-0 rounded-xl border border-slate-200 p-2 text-ink-400 transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-500"
                      aria-label={t('topbarNotificationsDelete')}
                      title={t('topbarNotificationsDelete')}
                      onClick={() => handleDeleteNotification(notification.id)}
                    >
                      <FiTrash2 className="h-4 w-4" />
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
