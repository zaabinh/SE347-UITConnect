import type { Metadata } from 'next';
import PostStorageCleanup from '@/features/posts/PostStorageCleanup';
import './globals.css';
import Providers from '@/shared/ui/Providers';

// Apply the saved or browser theme before paint to avoid a light flash on reload.
const themeScript = `(() => {
  let theme;
  try { theme = localStorage.getItem('forum_theme'); } catch {}
  document.documentElement.classList.toggle('dark',
    theme === 'dark' || (theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches));
})();`;

export const metadata: Metadata = {
  title: 'UITConnect',
  description: 'UITConnect student forum for technology discussions and knowledge sharing',
  icons: {
    icon: '/images/uit.png',
    shortcut: '/images/uit.png',
    apple: '/images/uit.png',
  },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="bg-forum-bg text-ink-900">
        <Providers>
          <PostStorageCleanup />
          {children}
        </Providers>
      </body>
    </html>
  );
}
