'use client';

import { ForumProvider } from '@/lib/forumStore';
import { LanguageProvider } from '@/lib/i18n';
import { ToastProvider } from '@/components/ui/Toast';
import { useEffect } from 'react';
import { startRealtimeNotifications } from '@/lib/realtime';

export default function Providers({ children }: { children: React.ReactNode }) {
  useEffect(() => startRealtimeNotifications(), []);
  return (
    <LanguageProvider>
      <ForumProvider>
        <ToastProvider>{children}</ToastProvider>
      </ForumProvider>
    </LanguageProvider>
  );
}
