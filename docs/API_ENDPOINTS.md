# Forum App API Endpoints Documentation

## Backend Base URL
`http://localhost:8000`

## Authentication (/auth)
- `POST /auth/login` - User login
- `POST /auth/register` - User registration
- `POST /auth/refresh` - Token refresh
- `GET /auth/me` - Current user info
- `POST /auth/logout` - Logout

## Posts (/api/posts)
- `POST /api/posts/` - Create post {title, content, cover_image}
- `GET /api/posts/feed` - Get feed posts (paginated skip/limit)
- `PUT /api/posts/{id}` - Update post
- `POST /api/posts/{id}/bookmark` - Toggle bookmark
- `GET /api/posts/{id}/share` - Get share URL

## Users (/users - from profileApi)
- `GET /users/me` - Current user profile
- `GET /users/{username}` - User profile
- `GET /users/{username}/posts` - User posts
- `GET /users/{username}/comments` - User comments
- `GET /users/{username}/bookmarks` - User bookmarks
- `PUT /users/me` - Update profile

## Comments (/comments)
- (to be confirmed)

## Follow (/follow)
- `POST /follow/{userId}` - Follow user
- `DELETE /follow/{userId}` - Unfollow

## Notifications (/users/me/notifications & Realtime)
Xem chi tiết kiến trúc, event contract và preference policy tại [NOTIFICATION_ARCHITECTURE.md](./NOTIFICATION_ARCHITECTURE.md).

### Current (Đã triển khai)
- `GET /users/me/notifications?unread_only=false&after_id=&limit=` - Get current user notifications; `after_id` supports reconnect resync, limit max 100
- `GET /users/me/notifications/unread-count` - Get unread notification count
- `POST /users/me/notifications/{notification_id}/read` - Mark a notification as read
- `POST /users/me/notifications/read-all` - Mark all current user notifications as read
- `DELETE /users/me/notifications/{notification_id}` - Delete a read notification (requires `is_read == true`)
- `WS /ws/notifications` - Realtime notifications and live post events. Browser handshake offers subprotocols `uitconnect.notifications.v1`, `bearer`, `<access_token>`; client can send `{"type":"subscribe_post","post_id":123}`.

### Planned (Thiết kế trong NT-01 / phối hợp ST-02)
- `GET /users/me/notification-preferences` - Get per-event / per-channel preferences (ST-02)
- `PUT /users/me/notification-preferences` - Update configurable notification preferences (ST-02; transactional/security emails locked)

Notes:
- All protected endpoints require `Authorization: Bearer <access_token>` (auto by axios).
- No `GET /api/posts/{id}` - use /feed + client find.
- Token in localStorage 'access_token'.
- Image: backend cover_image, frontend map to image.

