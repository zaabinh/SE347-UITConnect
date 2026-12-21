'use client';

import Tabs from '@/shared/ui/Tabs';

export type ProfileTab = 'posts' | 'about' | 'activity' | 'bookmarks';

type ProfileTabsProps = {
  showBookmarks: boolean;
  value: ProfileTab;
  onChange: (value: ProfileTab) => void;
};

const items: Array<{ value: ProfileTab; label: string }> = [
  { value: 'posts', label: 'Posts' },
  { value: 'about', label: 'About' },
  { value: 'activity', label: 'Activity' },
  { value: 'bookmarks', label: 'Saved posts' },
];

export default function ProfileTabs({ value, onChange, showBookmarks }: Readonly<ProfileTabsProps>) {
  return <Tabs items={showBookmarks ? items : items.filter((item) => item.value !== 'bookmarks')} value={value} onChange={onChange} />;
}
