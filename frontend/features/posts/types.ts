import type { UserProfile } from '@/features/users/types';

export type ApiAuthor = {
  id: string;
  username: string | null;
  full_name: string;
  avatar_url: string | null;
  bio: string | null;
  role: string;
};

export type ApiPost = {
  id: number;
  user_id: string;
  title: string;
  content: string;
  cover_image: string | null;
  cover_media_id?: string | null;
  original_post_id?: number | null;
  status: string | null;
  requested_new_tags?: string[];
  tags: string[];
  created_at: string;
  updated_at?: string | null;
  author: ApiAuthor;
  likes_count: number;
  comments_count: number;
  views_count: number;
  shares_count: number;
  trending_score: number;
  is_liked: boolean;
  is_bookmarked: boolean;
};

export type ApiComment = {
  id: number;
  status: string;
  post_id: number;
  user_id: string;
  parent_id: number | null;
  content: string;
  created_at: string;
  author: ApiAuthor;
  replies: ApiComment[];
  likes_count: number;
  is_liked: boolean;
};

export type Post = {
  id: number;
  authorId: string;
  status?: string | null;
  title: string;
  content: string;
  excerpt: string;
  tags: string[];
  image: string;
  coverMediaId?: string | null;
  createdAt: string;
  likes: number;
  comments: number;
  shares: number;
  views: number;
  trendingScore: number;
};

export type Comment = {
  id: number;
  postId: number;
  parentId: number | null;
  authorId: string;
  content: string;
  createdAt: string;
};

export type CommentNode = Comment & {
  status: string;
  author: UserProfile;
  replies: CommentNode[];
  likesCount: number;
  isLiked: boolean;
};

export type EditorPostDraft = {
  coverMediaId?: string | null;
  title: string;
  content: string;
  tags: string[];
  image: string;
};
