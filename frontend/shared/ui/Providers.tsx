'use client';

import { LanguageProvider } from '@/shared/i18n';
import { ToastProvider } from '@/shared/ui/Toast';

export default function Providers({ children }: { children: React.ReactNode }) {
  return (
    <LanguageProvider>
      <ToastProvider>{children}</ToastProvider>
    </LanguageProvider>
  );
}
