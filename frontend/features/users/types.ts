export type UserProfile = {
  id: string;
  name: string;
  username: string;
  avatar: string;
  bio: string;
  role: string;
  followers: number;
  following: number;
  followingIds: string[];
  likedPostIds: number[];
  bookmarkedPostIds: number[];
  likedCommentIds: number[];
  isCurrentUser?: boolean;
  isFollowing?: boolean;
};
