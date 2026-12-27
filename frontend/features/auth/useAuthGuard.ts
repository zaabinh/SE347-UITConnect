'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { isAxiosError } from 'axios';
import { clearAuthSession } from '@/shared/api/axios';
import { fetchCurrentUser, takeSignedInUser } from '@/features/auth/api';

function resolveProtectedDestination(currentPath: string, user: { status: string; is_verified: boolean; profile_completed: boolean; email: string }) {
  if (user.status === 'deleted') {
    return '/login';
  }
  if (user.status === 'banned') {
    return `/login?status=banned&email=${encodeURIComponent(user.email)}`;
  }
  if (!user.profile_completed && !currentPath.startsWith('/complete-profile')) {
    return '/complete-profile';
  }
  return null;
}

export function useAuthGuard() {
  const router = useRouter();
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);
  const [isAdmin, setIsAdmin] = useState(false);
  const [sessionError, setSessionError] = useState(false);
  const [userEmail, setUserEmail] = useState('');
  const [userId, setUserId] = useState('');

  useEffect(() => {
    let isMounted = true;

    const verifySession = async () => {
      try {
        const currentUser = takeSignedInUser() ?? await fetchCurrentUser();
        if (!isMounted) {
          return;
        }
        setUserEmail(currentUser.email);
        setUserId(currentUser.id);
        setIsAdmin(currentUser.role.toLowerCase() === 'admin');
        const redirectTo = resolveProtectedDestination(window.location.pathname, currentUser);
        if (redirectTo) {
          router.replace(redirectTo);
          return;
        }
        setIsCheckingAuth(false);
      } catch (error) {
        if (!isMounted) return;
        const status = isAxiosError(error) ? error.response?.status : undefined;
        if (status === 401 || status === 403 || status === 404) {
          clearAuthSession();
          router.replace('/login');
          return;
        }
        setSessionError(true);
        setIsCheckingAuth(false);
      }
    };

    void verifySession();

    return () => {
      isMounted = false;
    };
  }, [router]);

  return { isCheckingAuth, userId, userEmail, sessionError, isAdmin };
}
