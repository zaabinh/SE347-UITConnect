'use client';

import { createContext, useContext, useEffect, useMemo, useState } from 'react';

type Locale = 'en' | 'vi';

type I18nContextValue = {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  toggleLocale: () => void;
  t: (key: TranslationKey) => string;
};

const LOCALE_STORAGE_KEY = 'forum_locale';

const translations = {
  topbarSearchPlaceholder: { en: 'Search', vi: 'Tìm kiếm' },
  topbarWorkspaceApps: { en: 'Workspace apps', vi: 'Ứng dụng làm việc' },
  topbarNotifications: { en: 'Notifications', vi: 'Thông báo' },
  topbarNotificationsLoading: { en: 'Loading notifications...', vi: 'Đang tải thông báo...' },
  topbarNotificationsEmpty: { en: 'No notifications yet.', vi: 'Chưa có thông báo nào.' },
  topbarNotificationsError: { en: 'Unable to load notifications.', vi: 'Không thể tải thông báo.' },
  topbarNotificationsMarkRead: { en: 'Mark as read', vi: 'Đánh dấu đã đọc' },
  topbarNotificationsDelete: { en: 'Delete notification', vi: 'Xóa thông báo' },
  topbarProfile: { en: 'Profile', vi: 'Hồ sơ' },
  topbarSettings: { en: 'Settings', vi: 'Cài đặt' },
  topbarLogout: { en: 'Logout', vi: 'Đăng xuất' },
  topbarOpenSidebarMenu: { en: 'Open sidebar menu', vi: 'Mở menu thanh bên' },
  topbarGuest: { en: 'Guest', vi: 'Khách' },
  topbarUserAvatar: { en: 'User avatar', vi: 'Ảnh đại diện' },
  topbarToggleLang: { en: 'Switch language', vi: 'Chuyển ngôn ngữ' },
  sidebarMenu: { en: 'Menu', vi: 'Menu' },
  sidebarExpand: { en: 'Expand sidebar', vi: 'Mở rộng thanh bên' },
  sidebarCollapse: { en: 'Collapse sidebar', vi: 'Thu gọn thanh bên' },
  sidebarClose: { en: 'Close sidebar', vi: 'Đóng thanh bên' },
  sidebarNewPost: { en: 'New post', vi: 'Bài viết mới' },
  sidebarForYou: { en: 'For You', vi: 'Dành cho bạn' },
  sidebarFollowing: { en: 'Following', vi: 'Đang theo dõi' },
  sidebarTrending: { en: 'Trending', vi: 'Thịnh hành' },
  sidebarExplore: { en: 'Explore', vi: 'Khám phá' },
  sidebarMyProfile: { en: 'My Profile', vi: 'Hồ sơ của tôi' },
  sidebarBookmarks: { en: 'Bookmarks', vi: 'Đã lưu' },
  sidebarSettings: { en: 'Settings', vi: 'Cài đặt' },
  sidebarAdmin: { en: 'Admin', vi: 'Quản trị' },
  sidebarLogout: { en: 'Logout', vi: 'Đăng xuất' },
  loginTitle: { en: 'Login', vi: 'Đăng nhập' },
  loginSubtitle: {
    en: 'Access your developer feed and bookmarks.',
    vi: 'Truy cập bảng tin và bài viết đã lưu của bạn.',
  },
  loginIdentifier: { en: 'Email or Username', vi: 'Email hoặc tên đăng nhập' },
  loginPassword: { en: 'Password', vi: 'Mật khẩu' },
  loginShowPassword: { en: 'Show password', vi: 'Hiện mật khẩu' },
  loginHidePassword: { en: 'Hide password', vi: 'Ẩn mật khẩu' },
  loginSubmit: { en: 'Login', vi: 'Đăng nhập' },
  loginSubmitting: { en: 'Logging in...', vi: 'Đang đăng nhập...' },
  loginForgot: { en: 'Forgot your password?', vi: 'Quên mật khẩu?' },
  loginReset: { en: 'Reset it', vi: 'Đặt lại' },
  loginBanned: { en: 'Your account has been banned', vi: 'Tài khoản của bạn đã bị khóa' },
  loginInvalidInput: {
    en: 'Please provide a valid email and at least 6 characters password.',
    vi: 'Vui lòng nhập email hợp lệ và mật khẩu có ít nhất 6 ký tự.',
  },
  loginWelcome: {
    en: 'Welcome back. Redirecting to your feed...',
    vi: 'Chào mừng bạn quay lại. Đang chuyển đến bảng tin...',
  },
  loginFailed: { en: 'Login failed. Please try again.', vi: 'Đăng nhập thất bại. Vui lòng thử lại.' },
  registerTitle: { en: 'Create account', vi: 'Tạo tài khoản' },
  registerSubtitle: {
    en: 'Join the forum and start sharing with the community.',
    vi: 'Tham gia diễn đàn và bắt đầu chia sẻ với cộng đồng.',
  },
  registerUsername: { en: 'Username', vi: 'Tên đăng nhập' },
  registerEmail: { en: 'Email', vi: 'Email' },
  registerFullName: { en: 'Full name', vi: 'Họ và tên' },
  registerPassword: { en: 'Password', vi: 'Mật khẩu' },
  registerConfirmPassword: { en: 'Confirm Password', vi: 'Xác nhận mật khẩu' },
  registerShowPassword: { en: 'Show password', vi: 'Hiện mật khẩu' },
  registerHidePassword: { en: 'Hide password', vi: 'Ẩn mật khẩu' },
  registerSubmit: { en: 'Register', vi: 'Đăng ký' },
  registerSubmitting: { en: 'Registering...', vi: 'Đang đăng ký...' },
  registerAlreadyRegistered: { en: 'Already registered?', vi: 'Đã có tài khoản?' },
  registerLogin: { en: 'Login', vi: 'Đăng nhập' },
  registerInvalidInput: {
    en: 'Please fill all fields correctly and ensure passwords match.',
    vi: 'Vui lòng điền đúng tất cả trường và đảm bảo mật khẩu khớp.',
  },
  registerSuccess: {
    en: 'Registration completed. Redirecting to login...',
    vi: 'Đăng ký thành công. Đang chuyển sang đăng nhập...',
  },
  registerFailed: { en: 'Registration failed. Please try again.', vi: 'Đăng ký thất bại. Vui lòng thử lại.' },
  landingTagline: { en: 'Technology Network', vi: 'Forum công nghệ cho sinh viên' },
  landingHeroBuild: { en: 'Build', vi: 'Build' },
  landingHeroCollaborate: { en: 'Collaborate', vi: 'Collaborate' },
  landingHeroAnd: { en: 'and', vi: 'and' },
  landingHeroLaunch: { en: 'Launch', vi: 'Launch' },
  landingDescription: {
    en: 'Connect with peers on internships, showcase projects, share technical insights, and build your professional network in one vibrant community.',
    vi: 'Kết nối với bạn bè để tìm thực tập, giới thiệu dự án, chia sẻ góc nhìn kỹ thuật và mở rộng mạng lưới chuyên nghiệp trong một cộng đồng sôi động.',
  },
  landingAuthWelcome: { en: 'Welcome', vi: 'Chào mừng' },
  landingAuthSignInTitle: { en: 'Sign in to UITConnect', vi: 'Đăng nhập vào UITConnect' },
  landingAuthCreateTitle: { en: 'Create your account', vi: 'Tạo tài khoản của bạn' },
  landingAuthSignInTab: { en: 'Sign in', vi: 'Đăng nhập' },
  landingAuthRegisterTab: { en: 'Register', vi: 'Đăng ký' },
  landingCollageContributors: { en: '+12 contributors', vi: '+12 cộng tác viên' },
  landingCollageInternship: { en: 'Internship', vi: 'Thực tập' },
  landingCollageTimeAgo: { en: '2h ago', vi: '2 giờ trước' },
  landingCollageInternRole: { en: 'Frontend Developer Intern', vi: 'Thực tập sinh Frontend Developer' },
  landingCollageInternCompany: { en: 'Tech Startup • Remote', vi: 'Startup công nghệ • Từ xa' },
  landingCollageInternStack: { en: 'React • Next.js', vi: 'React • Next.js' },
  landingCollageApply: { en: 'Apply', vi: 'Ứng tuyển' },
  landingCollageDiscussion: { en: 'Discussion', vi: 'Thảo luận' },
  landingCollageReplies: { en: '12 replies', vi: '12 phản hồi' },
  landingCollageQuestion: {
    en: 'Best React architecture for scalable apps?',
    vi: 'Kiến trúc React nào tốt nhất cho ứng dụng mở rộng?',
  },
  feedCheckingSession: { en: 'Checking session...', vi: 'Đang kiểm tra phiên đăng nhập...' },
  feedSettings: { en: 'Feed settings', vi: 'Tùy chọn bảng tin' },
  feedPostsCount: { en: 'posts', vi: 'bài viết' },
  feedTagsCount: { en: 'tags', vi: 'thẻ' },
  feedSavedCount: { en: 'saved', vi: 'đã lưu' },
  feedFollowingEmpty: {
    en: 'You are not following anyone yet, redirecting to main feed...',
    vi: 'Bạn chưa follow người nào, redirect về bảng tin chính...',
  },
  feedPending: { en: 'Post submitted for moderation.', vi: 'Bài viết đã được gửi và đang chờ duyệt.' },
  feedCreateSuccess: { en: 'Post published successfully.', vi: 'Đăng bài thành công.' },
  feedCreateError: { en: 'Unable to publish post. Please try again.', vi: 'Không thể đăng bài. Vui lòng thử lại.' },
  feedQuickTitlePlaceholder: { en: 'Title (optional)', vi: 'Tiêu đề (tuỳ chọn)' },
  feedQuickContentPlaceholder: { en: 'What are you thinking?', vi: 'Bạn đang nghĩ gì?' },
  feedQuickTagsPlaceholder: {
    en: 'Tags separated by commas (example: react, nextjs)',
    vi: 'Tags, cách nhau bằng dấu phẩy (ví dụ: react, nextjs)',
  },
  feedPublishing: { en: 'Publishing...', vi: 'Đang đăng...' },
  feedPublish: { en: 'Publish', vi: 'Đăng bài' },
  feedOpenFullComposer: { en: 'Open full composer', vi: 'Mở trình soạn đầy đủ' },
  feedAddMedia: { en: 'Add media', vi: 'Thêm ảnh' },
  feedAiDraft: { en: 'AI draft', vi: 'Gợi ý AI' },
  feedSearchResults: { en: 'Search results for', vi: 'Kết quả tìm kiếm cho' },
  feedNoPostsTitle: { en: 'No posts found', vi: 'Không tìm thấy bài viết' },
  feedNoPostsDesc: {
    en: 'Try another keyword or clear the current tag filter.',
    vi: 'Hãy thử từ khóa khác hoặc xóa bộ lọc thẻ.',
  },
  feedFilterTitle: { en: 'Filter by topic', vi: 'Lọc theo chủ đề' },
  feedFilterDesc: {
    en: 'Use tags to focus the feed without breaking reading flow.',
    vi: 'Dùng thẻ để tập trung bảng tin mà vẫn giữ mạch đọc.',
  },
  feedFilterClear: { en: 'Clear filter', vi: 'Xóa bộ lọc' },
  feedTabForYou: { en: 'For You', vi: 'Dành cho bạn' },
  feedTabFollowing: { en: 'Following', vi: 'Đang theo dõi' },
  feedTabTrending: { en: 'Trending', vi: 'Thịnh hành' },
  feedSort: { en: 'Sort', vi: 'Sắp xếp' },
  feedSortLatest: { en: 'Latest', vi: 'Mới nhất' },
  feedSortTrending: { en: 'Trending', vi: 'Thịnh hành' },
  feedSortMostLiked: { en: 'Most liked', vi: 'Nhiều thích nhất' },
  feedSortMostCommented: { en: 'Most commented', vi: 'Nhiều bình luận nhất' },
  verifyEmailDefault: { en: 'Please verify your email.', vi: 'Vui lòng xác minh email của bạn.' },
  verifyEmailSuccess: { en: 'Email verified successfully.', vi: 'Xác minh email thành công.' },
  verifyEmailInvalid: {
    en: 'Verification token is invalid or expired.',
    vi: 'Mã xác minh không hợp lệ hoặc đã hết hạn.',
  },
  verifyEmailTitle: { en: 'Verify email', vi: 'Xác minh email' },
  verifyEmailSent: { en: 'Verification email sent.', vi: 'Đã gửi lại email xác minh.' },
  verifyEmailSending: { en: 'Sending...', vi: 'Đang gửi...' },
  verifyEmailResend: { en: 'Resend verification', vi: 'Gửi lại xác minh' },
  profileLoading: { en: 'Loading profile...', vi: 'Đang tải hồ sơ...' },
  profileUnavailable: { en: 'Profile unavailable', vi: 'Không thể truy cập hồ sơ' },
  profileNotFound: { en: 'Profile not found.', vi: 'Không tìm thấy hồ sơ.' },
  profileNoActivity: { en: 'No activity yet.', vi: 'Chưa có hoạt động nào.' },
  profileRemovedPost: { en: 'Post removed', vi: 'Bài viết đã bị xóa' },
  profileViewPost: { en: 'View post', vi: 'Xem bài viết' },
  profileGoDiscussion: { en: 'Go to discussion', vi: 'Đi tới thảo luận' },
  profileNoBio: { en: 'This user has not added a bio yet.', vi: 'Người dùng này chưa thêm tiểu sử.' },
  profileNoPostsYet: { en: 'No posts yet.', vi: 'Chưa có bài viết nào.' },
  profileNoSavedYet: { en: 'No saved posts yet.', vi: 'Chưa có bài đã lưu.' },
  profileSavedPrivate: {
    en: 'Saved posts are only visible on your own profile.',
    vi: 'Mục đã lưu chỉ hiển thị trên hồ sơ của bạn.',
  },
  postInvalidId: { en: 'Invalid post id.', vi: 'Mã bài viết không hợp lệ.' },
  postLoadError: { en: 'Unable to load this post.', vi: 'Không thể tải bài viết này.' },
  postLoading: { en: 'Loading post...', vi: 'Đang tải bài viết...' },
  postNotFound: { en: 'Post not found', vi: 'Không tìm thấy bài viết' },
  postNotFoundDesc: {
    en: 'The post may have been removed or the URL is incorrect.',
    vi: 'Bài viết có thể đã bị xóa hoặc URL không chính xác.',
  },
  postBackToFeed: { en: 'Back to feed', vi: 'Quay lại bảng tin' },
  postRelatedTitle: { en: 'Related posts', vi: 'Bài viết liên quan' },
  postNoImage: { en: 'No image', vi: 'Không có ảnh' },
  authorFollowers: { en: 'Followers', vi: 'Người theo dõi' },
  authorViewProfile: { en: 'View profile', vi: 'Xem hồ sơ' },
  authorFollowed: { en: 'Following', vi: 'Đã theo dõi' },
  authorUnfollowed: { en: 'Unfollowed', vi: 'Đã bỏ theo dõi' },
} satisfies Record<string, Record<Locale, string>>;

type TranslationKey = keyof typeof translations;

const I18nContext = createContext<I18nContextValue | null>(null);

export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>('en');

  useEffect(() => {
    const savedLocale = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (savedLocale === 'en' || savedLocale === 'vi') {
      setLocaleState(savedLocale);
    }
  }, []);

  useEffect(() => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = (nextLocale: Locale) => setLocaleState(nextLocale);

  const toggleLocale = () => {
    setLocaleState((prev) => (prev === 'en' ? 'vi' : 'en'));
  };

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      setLocale,
      toggleLocale,
      t: (key: TranslationKey) => translations[key][locale],
    }),
    [locale]
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const context = useContext(I18nContext);

  if (!context) {
    throw new Error('useI18n must be used within a LanguageProvider');
  }

  return context;
}
