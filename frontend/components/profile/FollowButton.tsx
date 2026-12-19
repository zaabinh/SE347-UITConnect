'use client';

import { useState } from 'react';
import { useToast } from '@/components/ui/Toast';
import { useI18n } from '@/lib/i18n';
import Button from '@/components/ui/Button';
import { followUser, unfollowUser } from '@/lib/profileApi';

type FollowButtonProps = {
  userId: string;
  isFollowing: boolean;
  onToggle: (nextFollowing: boolean) => void;
};

export default function FollowButton({ userId, isFollowing, onToggle }: FollowButtonProps) {
  const { pushToast } = useToast();
  const { t } = useI18n();
  const [loading, setLoading] = useState(false);

  const handleToggle = async () => {
    if (loading) {
      return;
    }

    setLoading(true);
    try {
      const nextFollowing = !isFollowing;
      if (nextFollowing) {
        await followUser(userId);
      } else {
        await unfollowUser(userId);
      }
      onToggle(nextFollowing);
    } catch {
      pushToast(t('actionFailed'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <Button variant={isFollowing ? 'outline' : 'primary'} onClick={handleToggle} disabled={loading || !userId}>
      {loading ? 'Saving...' : isFollowing ? 'Following' : 'Follow'}
    </Button>
  );
}
