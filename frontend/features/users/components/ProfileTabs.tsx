'use client';

import Tabs from '@/shared/ui/Tabs';
import { useI18n } from '@/shared/i18n';

export type ProfileTab = 'posts' | 'about' | 'activity' | 'bookmarks';

type ProfileTabsProps = {
  showBookmarks: boolean;
  value: ProfileTab;
  onChange: (value: ProfileTab) => void;
};

const items = [
  { value: 'posts', label: 'profileTabPosts' },
  { value: 'about', label: 'profileTabAbout' },
  { value: 'activity', label: 'profileTabActivity' },
  { value: 'bookmarks', label: 'profileTabSaved' },
] as const satisfies ReadonlyArray<{ value: ProfileTab; label: string }>;

export default function ProfileTabs({ value, onChange, showBookmarks }: Readonly<ProfileTabsProps>) {
  const { t } = useI18n();
  const visible = showBookmarks ? items : items.filter((item) => item.value !== 'bookmarks');
  return <Tabs items={visible.map((item) => ({ value: item.value, label: t(item.label) }))} value={value} onChange={onChange} />;
}
