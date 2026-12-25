'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { LanguageProvider } from '@/shared/i18n';
import { ToastProvider } from '@/shared/ui/Toast';

type Theme = 'light' | 'dark';
const ThemeContext = createContext<{ isDark: boolean; toggleTheme: () => void } | null>(null);

export function useTheme() {
  const context = useContext(ThemeContext);
  if (!context) throw new Error('useTheme must be used inside Providers');
  return context;
}

export default function Providers({ children }: { children: React.ReactNode }) {
  const [isDark, setIsDark] = useState(false);
  const preference = useRef<Theme | null>(null);

  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    try {
      const stored = localStorage.getItem('forum_theme');
      preference.current = stored === 'light' || stored === 'dark' ? stored : null;
    } catch {
      // Follow the browser when storage is unavailable.
    }

    const syncTheme = () => {
      const dark = preference.current ? preference.current === 'dark' : media.matches;
      document.documentElement.classList.toggle('dark', dark);
      setIsDark(dark);
    };
    const syncStorage = (event: StorageEvent) => {
      if (event.key !== 'forum_theme' && event.key !== null) return;
      preference.current = event.newValue === 'light' || event.newValue === 'dark' ? event.newValue : null;
      syncTheme();
    };

    syncTheme();
    media.addEventListener('change', syncTheme);
    window.addEventListener('storage', syncStorage);
    return () => {
      media.removeEventListener('change', syncTheme);
      window.removeEventListener('storage', syncStorage);
    };
  }, []);

  const toggleTheme = useCallback(() => {
    const dark = !document.documentElement.classList.contains('dark');
    preference.current = dark ? 'dark' : 'light';
    document.documentElement.classList.toggle('dark', dark);
    setIsDark(dark);
    try {
      localStorage.setItem('forum_theme', preference.current);
    } catch {
      // Keep the selection for this session when storage is unavailable.
    }
  }, []);

  const theme = useMemo(() => ({ isDark, toggleTheme }), [isDark, toggleTheme]);

  return (
    <ThemeContext.Provider value={theme}>
      <LanguageProvider>
        <ToastProvider>{children}</ToastProvider>
      </LanguageProvider>
    </ThemeContext.Provider>
  );
}
