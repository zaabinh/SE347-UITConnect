'use client';

import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { FiMenu, FiMoon, FiSun } from 'react-icons/fi';
import Avatar from '@/shared/ui/Avatar';
import { getStoredUser } from '@/shared/api/axios';
import { logout } from '@/features/auth/api';
import { useI18n } from '@/shared/i18n';
import NotificationMenu from '@/features/notifications/NotificationMenu';
import { useTheme } from '@/shared/ui/Providers';

type TopbarProps = {
  isSidebarCollapsed: boolean;
  onOpenMobileSidebar: () => void;
  userEmail: string;
  searchQuery?: string;
  onSearchChange?: (value: string, composing?: boolean) => void;
  /** Control shown beside the search box, such as the feed sort. */
  searchAction?: ReactNode;
};

const SEARCH_HINTS = ['topbarSearchKeyword', 'topbarSearchHashtag', 'topbarSearchPerson'] as const;

// A magnifier with a spark in its lens; the spark turns when the search box takes focus.
function SmartSearchIcon() {
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" className="pointer-events-none absolute left-4 top-1/2 h-6 w-6 -translate-y-1/2">
      <defs>
        <linearGradient id="smart-search" x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
          <stop stopColor="#2457E6" />
          <stop offset="0.6" stopColor="#48C8FF" />
          <stop offset="1" stopColor="#59D7B8" />
        </linearGradient>
      </defs>
      <path d="M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5" stroke="url(#smart-search)" strokeWidth="2" strokeLinecap="round" />
      <path
        d="M10.5 6.5c.4 2.6 1.4 3.6 4 4-2.6.4-3.6 1.4-4 4-.4-2.6-1.4-3.6-4-4 2.6-.4 3.6-1.4 4-4Z"
        fill="url(#smart-search)"
        className="origin-center [transform-box:fill-box] motion-safe:transition-transform motion-safe:duration-700 motion-safe:group-focus-within:rotate-180"
      />
    </svg>
  );
}

// A native placeholder cannot animate, so this text sits over the empty input.
function SearchHint() {
  const { t } = useI18n();
  const [index, setIndex] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => setIndex((current) => (current + 1) % SEARCH_HINTS.length), 2500);
    return () => clearInterval(timer);
  }, []);

  return <span key={index} className="truncate motion-safe:animate-rise">{t(SEARCH_HINTS[index])}</span>;
}

function Topbar({ onOpenMobileSidebar, userEmail, searchQuery = '', onSearchChange, searchAction }: Readonly<TopbarProps>) {
  const router = useRouter();
  const pathname = usePathname();
  const { locale, toggleLocale, t } = useI18n();
  const { isDark, toggleTheme } = useTheme();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [isSearchFocused, setIsSearchFocused] = useState(false);
  const [isNotificationOpen, setIsNotificationOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const composing = useRef(false);
  const storedUser = useMemo(() => getStoredUser(), []);
  const displayEmail = storedUser?.email || userEmail;

  useEffect(() => {
    const closeMenu = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setIsProfileOpen(false);
        setIsNotificationOpen(false);
      }
    };

    document.addEventListener('mousedown', closeMenu);
    return () => document.removeEventListener('mousedown', closeMenu);
  }, []);

  const handleLogout = async () => {
    await logout();
    setIsProfileOpen(false);
    router.push('/login');
  };

  return (
    <header className="sticky top-0 z-50 shadow-card md:flex md:h-[5.25rem] md:items-center bg-forum-navigation px-4 py-3">
      <div className="flex w-full flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/feed" className="hidden cursor-default select-none items-center gap-3 rounded-2xl md:inline-flex">
            <div className="flex h-10 w-10 items-center justify-center rounded-2xl shadow-sm bg-forum-surface">
              <Image src="/images/uit.png" alt="UIT logo" width={28} height={28} className="h-7 w-7 object-contain" priority />
            </div>
            <p className="text-lg font-semibold tracking-tight text-ink-900">UITConnect</p>
          </Link>
          <button
            type="button"
            onClick={onOpenMobileSidebar}
            className="flex h-10 w-10 items-center justify-center rounded-2xl shadow-sm hover:bg-uit-50 bg-forum-surface text-ink-600 transition-all duration-200 hover:text-uit-700 md:hidden"
            aria-label={t('topbarOpenSidebarMenu')}
          >
            <FiMenu className="h-5 w-5" />
          </button>
        </div>

        <div className="order-3 w-full md:order-none md:flex-1 md:px-4">
          <div className="mx-auto flex w-full max-w-3xl items-center gap-2">
            <label className="group relative block min-w-0 flex-1">
              <span aria-hidden className="absolute -inset-0.5 rounded-[24px] bg-gradient-to-r from-uit-600 via-ai-cyan to-uit-600 bg-[length:200%_200%] opacity-0 transition-opacity duration-300 group-focus-within:opacity-100 motion-safe:group-focus-within:animate-gradient" />
              <input
                type="search"
                aria-label={t('topbarSearchPlaceholder')}
                value={searchQuery}
                onKeyDown={(event) => {
                  if (!composing.current && !event.nativeEvent.isComposing && event.key === 'Enter' && pathname !== '/feed' && searchQuery.trim()) {
                    router.push('/feed?q=' + encodeURIComponent(searchQuery.trim()));
                  }
                }}
                onCompositionStart={(event) => {
                  composing.current = true;
                  onSearchChange?.(event.currentTarget.value, true);
                }}
                onCompositionEnd={(event) => {
                  composing.current = false;
                  onSearchChange?.(event.currentTarget.value, false);
                }}
                onChange={(event) => onSearchChange?.(event.target.value, composing.current)}
                onFocus={() => setIsSearchFocused(true)}
                onBlur={() => setIsSearchFocused(false)}
                autoComplete="off"
                className="relative h-14 w-full rounded-[22px] field bg-forum-surface pl-[3.25rem] pr-4 text-sm text-ink-700 focus:ring-0"
              />
              <SmartSearchIcon />
              {searchQuery ? null : (
                <span aria-hidden className="pointer-events-none absolute inset-y-0 left-[3.25rem] right-4 flex items-center overflow-hidden text-sm text-ink-500">
                  {isSearchFocused ? <SearchHint /> : <span className="truncate">{t('topbarSearchPlaceholder')}</span>}
                </span>
              )}
            </label>
            {searchAction}
          </div>
        </div>

        <div className="flex items-center gap-2" ref={menuRef}>
          <button
            type="button"
            onClick={toggleTheme}
            className="flex h-11 w-11 items-center justify-center rounded-2xl shadow-sm hover:bg-uit-50 bg-forum-surface text-ink-600 transition-colors hover:text-uit-700"
            aria-label={t(isDark ? 'topbarLightMode' : 'topbarDarkMode')}
            title={t(isDark ? 'topbarLightMode' : 'topbarDarkMode')}
          >
            {isDark ? <FiSun className="h-5 w-5" /> : <FiMoon className="h-5 w-5" />}
          </button>
          <button
            type="button"
            onClick={toggleLocale}
            className="flex h-11 min-w-14 items-center justify-center rounded-2xl shadow-sm hover:bg-uit-50 bg-forum-surface px-3 text-xs font-semibold uppercase tracking-wide text-ink-600 transition-all duration-200 hover:text-uit-700"
            aria-label={t('topbarToggleLang')}
            title={t('topbarToggleLang')}
          >
            {locale}
          </button>
          <NotificationMenu
            isNotificationOpen={isNotificationOpen}
            onToggle={() => {
              setIsNotificationOpen((prev) => !prev);
              setIsProfileOpen(false);
            }}
          />
          <div className="relative">
            <button
              type="button"
              className="flex items-center gap-3 rounded-[22px] shadow-sm hover:bg-uit-50 bg-forum-surface px-2 py-1.5 transition-all duration-200"
              onClick={() => {
                setIsProfileOpen((prev) => !prev);
                setIsNotificationOpen(false);
              }}
            >
              <Avatar src={storedUser?.avatar_url} alt={storedUser?.full_name || t('topbarUserAvatar')} size={36} />
              <div className="hidden text-left lg:block">
                <p className="max-w-36 truncate text-sm font-semibold text-ink-800">{displayEmail || t('topbarGuest')}</p>
              </div>
            </button>
            {isProfileOpen ? (
              <div className="absolute right-0 top-14 w-52 rounded-[24px] shadow-float bg-forum-surface p-2">
                <button
                  type="button"
                  className="block w-full rounded-2xl px-3 py-2.5 text-left text-sm text-ink-700 transition-all duration-200 hover:bg-uit-50"
                  onClick={() => {
                    if (storedUser?.username) {
                      router.push(`/profile/${storedUser.username}`);
                    } else {
                      router.push('/login');
                    }
                    setIsProfileOpen(false);
                  }}
                >
                  {t('topbarProfile')}
                </button>
                <button
                  type="button"
                  className="block w-full rounded-2xl px-3 py-2.5 text-left text-sm text-rose-500 transition-all duration-200 hover:bg-rose-50"
                  onClick={handleLogout}
                >
                  {t('topbarLogout')}
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </header>
  );
}

export default memo(Topbar);
