import type { ApiAuthor, ApiPost, Post } from '@/features/posts/types';
import type { UserProfile } from '@/features/users/types';

export const FALLBACK_AVATAR = '/images/uit.png';

export function mapAuthor(author: ApiAuthor): UserProfile {
  const resolvedUsername = author.username || author.id;
  return {
    id: author.id,
    name: author.full_name || resolvedUsername,
    username: resolvedUsername,
    avatar: author.avatar_url || FALLBACK_AVATAR,
    bio: author.bio || '',
    role: author.role || 'Student',
    followers: 0,
    following: 0,
    followingIds: [],
    likedPostIds: [],
    bookmarkedPostIds: [],
    likedCommentIds: [],
  };
}

export function mapPost(post: ApiPost): Post {
  return {
    id: post.id,
    authorId: post.user_id,
    title: post.title,
    content: post.content,
    excerpt: `${post.content.slice(0, 120)}${post.content.length > 120 ? '...' : ''}`,
    tags: post.tags || [],
    image: post.cover_image || '',
    coverMediaId: post.cover_media_id,
    createdAt: post.created_at,
    likes: post.likes_count || 0,
    comments: post.comments_count || 0,
    shares: post.shares_count || 0,
    views: post.views_count || 0,
    trendingScore: post.trending_score || 0,
  };
}
