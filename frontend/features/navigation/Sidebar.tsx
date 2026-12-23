'use client';

import { memo, useMemo } from 'react';
import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import {
  FiBookmark,
  FiChevronLeft,
  FiHome,
  FiLogOut,
  FiPlusSquare,
  FiShield,
  FiTrendingUp,
  FiUsers
} from 'react-icons/fi';
import { getStoredUser } from '@/shared/api/axios';
import { logout } from '@/features/auth/api';
import { useI18n } from '@/shared/i18n';

type SidebarProps = {
  isCollapsed: boolean;
  isMobileOpen: boolean;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
};

type SidebarItem = {
  label: string;
  href: string;
  icon: typeof FiHome;
  match?: 'exact' | 'startsWith';
};

function Sidebar({ isCollapsed, isMobileOpen, onToggleCollapse, onCloseMobile }: SidebarProps) {
  const { t } = useI18n();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const storedUser = useMemo(() => getStoredUser(), []);
  const currentProfileHref = storedUser?.username ? `/profile/${storedUser.username}` : '/profile/current-user';
  const desktopWidthClass = isCollapsed ? 'md:w-16' : 'md:w-60';
  const sectionVisibilityClass = isCollapsed ? 'md:hidden' : 'md:block';
    const isAdmin = storedUser?.role?.toLowerCase() === 'admin';
  const menuItems = useMemo<SidebarItem[]>(
    () => [
      { label: t('sidebarForYou'), href: '/feed', icon: FiHome, match: 'exact' },
      { label: t('sidebarFollowing'), href: '/feed?tab=following', icon: FiUsers, match: 'exact' },
      { label: t('sidebarTrending'), href: '/feed?tab=trending', icon: FiTrendingUp, match: 'exact' },
      { label: t('sidebarBookmarks'), href: `${currentProfileHref}?tab=bookmarks`, icon: FiBookmark },
      ...(isAdmin ? [{ label: t('sidebarAdmin'), href: '/dashboard', icon: FiShield, match: 'startsWith' as const }] : []),
    ],
    [currentProfileHref, isAdmin, t]
  );

  const isItemActive = ({ href, label, match = 'exact' }: SidebarItem) => {
    if (match === 'startsWith') {
      if (label === t('sidebarMyProfile')) {
        return pathname.startsWith('/users');
      }

      return pathname.startsWith(href);
    }

    if (href.includes('?')) {
      const [path, query] = href.split('?');
      return pathname === path && searchParams.get('tab') === new URLSearchParams(query).get('tab');
    }

    if (href === '/feed') {
      return pathname === '/feed' && !searchParams.get('tab');
    }

    return pathname === href;
  };

  const isCreateActive = pathname === '/create' || pathname === '/post/create';

  return (
    <>
      {isMobileOpen ? <button type="button" className="fixed inset-0 z-[55] bg-slate-950/30 md:hidden" onClick={onCloseMobile} aria-label={t('sidebarClose')} /> : null}
      <aside
        className={`fixed inset-y-0 left-0 z-[60] md:z-40 flex h-[100dvh] max-h-[100dvh] w-60 md:top-[5.25rem] md:h-auto md:max-h-none flex-col overflow-hidden border-r border-forum-border bg-forum-navigation py-4 transition-[width,padding,transform] duration-300 ease-in-out ${isCollapsed ? 'px-3 md:px-2' : 'px-3'} ${
          isMobileOpen ? 'translate-x-0' : '-translate-x-full'
        } ${desktopWidthClass} md:translate-x-0`}
      >
        <div className={`mb-5 flex items-center ${isCollapsed ? 'justify-center' : 'justify-between'} gap-3`}>
          <div className={`min-w-0 ${sectionVisibilityClass}`}>
            <p className="text-[13px] font-medium text-ink-400">{t('sidebarMenu')}</p>
          </div>
          <button
            type="button"
            onClick={onToggleCollapse}
            className={`hidden h-10 w-10 items-center justify-center rounded-2xl border border-forum-border bg-forum-surface text-ink-600 transition-transform duration-300 ease-in-out hover:border-uit-300 hover:text-uit-700 md:flex ${
              isCollapsed ? 'rotate-180' : ''
            }`}
            aria-label={isCollapsed ? t('sidebarExpand') : t('sidebarCollapse')}
          >
            <FiChevronLeft className="h-5 w-5" />
          </button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col">
          <div className={`sidebar-scroll min-h-0 overflow-y-auto ${isCollapsed ? 'pr-0' : 'pr-1'}`}>
            <div className="mb-5">
              <Link
                href="/create"
                onClick={onCloseMobile}
                aria-current={isCreateActive ? 'page' : undefined}
                title={t('sidebarNewPost')}
                className={`group flex h-12 items-center gap-3 overflow-hidden rounded-2xl pr-3 text-[15px] font-medium transition-all duration-300 ease-in-out ${
                  isCreateActive ? 'bg-uit-600 text-white font-semibold' : 'text-ink-600 hover:bg-slate-100 hover:text-ink-900'
                } w-full ${isCollapsed ? 'md:pr-0' : ''}`}
              >
                <span
                  className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl transition-all duration-200 ease-in-out ${
                    isCreateActive ? 'text-white' : 'text-ink-500 group-hover:text-ink-900'
                  }`}
                >
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center">
                    <FiPlusSquare className="h-5 w-5 shrink-0" />
                  </span>
                </span>
                <span
                  className={`inline-block overflow-hidden whitespace-nowrap leading-none transition-[opacity,transform,max-width] duration-200 ease-in-out delay-50 will-change-[opacity,transform] ${
                    isCollapsed ? 'md:opacity-0 md:translate-x-1.5 md:max-w-0' : 'opacity-100 translate-x-0 max-w-[9rem]'
                  }`}
                >
                  {t('sidebarNewPost')}
                </span>
              </Link>
            </div>

            <nav className="space-y-1.5">
              {menuItems.map((item) => {
                const { label, href, icon: Icon } = item;
                const isActive = isItemActive(item);

                return (
                  <Link
                    key={label}
                    href={href}
                    onClick={onCloseMobile}
                    aria-current={isActive ? 'page' : undefined}
                    title={label}
                    className={`group flex h-12 items-center gap-3 rounded-2xl pr-3 text-[15px] font-medium transition-colors duration-200 ${
                      isActive ? 'bg-uit-600 text-white font-semibold' : 'text-ink-600 hover:bg-slate-100 hover:text-ink-900'
                    } ${isCollapsed ? 'md:pr-0' : ''}`}
                  >
                    <span
                      className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl ${
                        isActive ? 'text-white' : 'text-ink-500 group-hover:text-ink-900'
                      }`}
                    >
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center">
                        <Icon className="h-5 w-5 shrink-0" />
                      </span>
                    </span>
                    <span
                      className={`inline-block overflow-hidden whitespace-nowrap leading-none transition-[opacity,transform,max-width] duration-200 ease-in-out delay-50 will-change-[opacity,transform] ${
                        isCollapsed ? 'md:opacity-0 md:translate-x-1.5 md:max-w-0' : 'opacity-100 translate-x-0 max-w-[10rem]'
                      }`}
                    >
                      {label}
                    </span>
                  </Link>
                );
              })}
            </nav>
          </div>
        </div>

        <button
          type="button"
          onClick={async () => {
            await logout();
            onCloseMobile();
            window.location.href = '/login';
          }}
          className={`mt-4 flex h-12 items-center gap-3 rounded-2xl pr-3 text-sm font-medium text-ink-500 transition-all duration-300 hover:bg-rose-50 hover:text-rose-500 ${
            isCollapsed ? 'md:pr-0' : ''
          }`}
        >
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center">
              <FiLogOut className="h-5 w-5 shrink-0" />
            </span>
          </span>
          <span
            className={`inline-block overflow-hidden whitespace-nowrap transition-[opacity,transform,max-width] duration-200 ease-in-out delay-50 will-change-[opacity,transform] ${
              isCollapsed ? 'md:opacity-0 md:translate-x-1.5 md:max-w-0' : 'opacity-100 translate-x-0 max-w-[8rem]'
            }`}
          >
            {t('sidebarLogout')}
          </span>
        </button>
      </aside>
    </>
  );
}

export default memo(Sidebar);
