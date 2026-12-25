'use client';

import { api } from '@/shared/api/axios';
import type { ApiPost } from '@/features/posts/types';
import type { FeedMode, SortOption } from '@/features/feed/types';

export type FeedResponse = {
  items: ApiPost[];
  meta: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
  };
};

export type SimilarPost = {
  post: ApiPost;
  similarity_score: number;
  similarity_reason: string;
};

export type SimilarPostsResponse = {
  items: SimilarPost[];
  meta: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
  };
};

export type CollaborativePost = {
  post: ApiPost;
  cf_score: number;
  cf_reason: string;
  similar_user_count: number;
};

export type CollaborativePostsResponse = {
  items: CollaborativePost[];
  meta: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
  };
};

export type ProfileBasedPost = {
  post: ApiPost;
  profile_score: number;
  recommendation_reason: string;
};

export type ProfileBasedPostsResponse = {
  items: ProfileBasedPost[];
  meta: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
  };
};

export type UserProfileSummary = {
  interest_tags: string[];
  major: string;
  academic_year: string;
  career_goal: string;
  profile_strength: number;
  recommendations_count: number;
  profile_completeness: Record<string, boolean>;
};

export type ProfileAnalysis = {
  user_id: string;
  profile_summary: UserProfileSummary;
  recommendation_message: string;
};

export async function getFeed(params: {
  page?: number;
  pageSize?: number;
  search?: string;
  tag?: string | null;
  mode?: FeedMode;
  sort?: SortOption;
}) {
  const response = await api.get<FeedResponse>('/feed', {
    params: {
      page: params.page ?? 1,
      page_size: params.pageSize ?? 10,
      search: params.search || undefined,
      tag: params.tag || undefined,
      mode: params.mode ?? 'for-you',
      sort: params.sort ?? 'latest',
    },
  });
  return response.data;
}

export type TrendingTag = {
  tag_name: string;
  post_count: number;
  trend_score: number;
};

export async function getTrendingTags() {
  // 168 hours (7 days) is the longest window the API accepts.
  const response = await api.get<{ items: TrendingTag[]; updated_at: string }>('/tags/trending', {
    params: { limit: 8, hours: 168 },
  });
  return response.data.items;
}

export async function getSimilarPosts(postId: number, params?: {
  limit?: number;
  min_similarity?: number;
}) {
  const response = await api.get<SimilarPostsResponse>(`/recommendations/posts/${postId}/similar`, {
    params: {
      limit: params?.limit ?? 5,
      min_similarity: params?.min_similarity ?? 0.1,
    },
  });
  return response.data;
}

export async function getCollaborativeRecommendations(params?: {
  page?: number;
  pageSize?: number;
  min_similarity?: number;
  daysBack?: number;
}) {
  const response = await api.get<CollaborativePostsResponse>('/recommendations/collaborative', {
    params: {
      page: params?.page ?? 1,
      page_size: params?.pageSize ?? 10,
      min_similarity: params?.min_similarity ?? 0.2,
      days_back: params?.daysBack ?? 30,
    },
  });
  return response.data;
}

export async function getProfileBasedRecommendations(params?: {
  page?: number;
  pageSize?: number;
  min_score?: number;
  daysBack?: number;
}) {
  const response = await api.get<ProfileBasedPostsResponse>('/recommendations/profile', {
    params: {
      page: params?.page ?? 1,
      page_size: params?.pageSize ?? 10,
      min_score: params?.min_score ?? 0.1,
      days_back: params?.daysBack ?? 30,
    },
  });
  return response.data;
}

export async function getUserProfileSummary() {
  const response = await api.get<UserProfileSummary>('/recommendations/profile-summary');
  return response.data;
}

export async function getProfileAnalysis() {
  const response = await api.get<ProfileAnalysis>('/recommendations/profile-analysis');
  return response.data;
}
