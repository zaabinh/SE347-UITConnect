# FE-03 · Kiểm kê thao tác trên giao diện

Đối chiếu [issue #4](https://github.com/zaabinh/SE347-UITConnect/issues/4) với `develop@4b1d52e` sau khi tích hợp [FE-01](ARCHITECTURE.md#frontend-modules-fe-01), [router v1](../../backend/app/api/v1/router.py), [quyền truy cập](../../backend/app/modules/auth/dependencies.py), [chính sách bài viết](../../backend/app/modules/posts/domain.py) và [API_CONTRACT](../API_CONTRACT.md). Bảng này ghi quyết định hiển thị của frontend. DTO, mã lỗi và danh sách consumer chính thức nằm trong contract sinh tự động từ OpenAPI và [inventory](../../backend/tests/frontend_api_inventory.json).

Đường dẫn HTTP bên dưới dùng tiền tố `/api/v1`. **TV** là tài khoản active đã hoàn thành hồ sơ. **Admin** là TV có role admin. **Có quyền xem** nghĩa là bài active hoặc tác giả/admin xem bài bị giới hạn, trừ bài đã xóa. Backend quyết định quyền cho từng request. “Có” xác nhận router và xử lý nghiệp vụ trên nhánh gốc, chưa xác nhận môi trường triển khai.

| Component | User action | API in OpenAPI? | Implemented? | Data source | Decision (keep/hide/replace) |
|---|---|---|---|---|---|
| LandingPage, AuthPanel | Đổi form, hiện mật khẩu, mở trang đăng nhập/đăng ký | Không cần | Client | State, Link | Keep |
| LandingCollage, metadata | Xem giới thiệu, ứng tuyển | Không có API ứng tuyển | Không | Nội dung tĩnh | Replace bằng mô tả tìm bài, thảo luận và lưu bài. Bỏ Apply, số liệu, tin tuyển dụng và quảng cáo AI |
| Features, FAQ, Testimonials, Footer | Nhóm riêng, AI, đánh giá và liên kết mẫu | Không có luồng tương ứng | Không mount trên landing | File tĩnh không được import | Hide, không dùng làm bằng chứng tính năng |
| RegisterForm | Đăng ký | POST `/auth/register` | Có, public | Username, email, mật khẩu, tên → VerificationResponse | Keep, chuyển đăng nhập sau 201. Không hứa gửi mail |
| LoginForm | Đăng nhập | POST `/auth/login` | Có, public | Identifier, mật khẩu → TokenResponse | Keep, kiểm tra danh tính trước điều hướng |
| useAuthGuard, LoginForm | Khôi phục phiên, xác định hồ sơ | GET `/auth/me` | Có, bearer | CurrentUserIdentityResponse | Keep, lỗi tạm thời cho thử lại |
| axios, Sidebar, Topbar | Làm mới phiên, đăng xuất | POST `/auth/refresh`, POST `/auth/logout` | Có, public với refresh token | Refresh token → TokenResponse hoặc 204 | Keep, đăng xuất xóa phiên cục bộ kể cả khi server lỗi |
| ForgotPassword, ResetPassword | Yêu cầu và đặt lại mật khẩu | POST `/auth/forgot-password`, POST `/auth/reset-password` | Có, public | Email → 202, token và mật khẩu → 200 MessageResponse | Keep, không xác nhận thư đã tới hộp thư |
| VerifyEmailPage | Xác minh, gửi lại | POST `/auth/verify-email`, POST `/auth/resend-verification` | Integrated | Token → is_verified=true; email → gửi lại liên kết qua Outbox | Trang xác minh token trong URL một lần, có biểu mẫu gửi lại |
| RegisterForm, AuthCallback | Google OAuth | GET `/auth/google/login`, GET `/auth/google/callback` | Router redirect 307, UI Planned | Provider và redirect | Hide entry point như baseline. Không bật OAuth |
| CompleteProfile | Hoàn tất hồ sơ, bỏ qua phần bổ sung | PUT `/users/me/profile-completion`, GET `/auth/me` | Có, đã đăng nhập | Thông tin hồ sơ → identity. Skip lưu cờ local sau kiểm tra | Keep, không gọi tags khi chưa đủ quyền |
| Sidebar, Topbar | Mở menu, thu gọn, đổi ngôn ngữ | Không cần | Client | State, localStorage | Keep. Bỏ nút workspace và gợi ý phím tắt không có handler |
| Sidebar, Topbar | Mở Settings | Không có API tuỳ chọn thông báo | Planned | Link cũ `/settings` | Hide mục trống, redirect về chỉnh sửa hồ sơ |
| FeedPage, Topbar, FeedTabs, FeedSort, FeedFilter | Tìm bài, lọc thẻ, For You, Following, Trending và sắp xếp | GET `/feed`, GET `/users/me` | Có, TV | search, tag, mode, sort, page, page_size → PostListResponse. Profile → following_count | Keep. TG-01 dùng `/feed?tag={slug}&q={text}` cho một hashtag và phần từ khóa. Khi cuộn hết trang hiện tại, Feed tải trang tiếp theo nếu còn bài. Đổi bộ lọc sẽ quay về trang đầu |
| PostList, PostEditor, hồ sơ | Chọn/bỏ thẻ, nhập thẻ mới | GET `/tags` | Có, TV | TagResponse[] và sở thích. Thẻ mới gửi cùng bài | Keep, ưu tiên sở thích rồi sắp xếp tên. Không gợi ý ngẫu nhiên |
| PostEditor (trang tạo bài) | Soạn nháp với AI | POST `/ai/drafts` | Có, TV, mặc định tắt | Chủ đề, ý chính, giọng văn, ngôn ngữ → bản nháp và thẻ có sẵn | Ẩn mặc định. Chỉ hiện khi build với `NEXT_PUBLIC_AI_DRAFT_ENABLED=true`. User xem trước, tự đưa vào form và tự đăng |
| Quick composer, PostEditor | Gợi ý ngữ nghĩa | Không | Planned | Không có nguồn AI | Hide, chờ TG-01 |
| Quick composer | Thêm media nhanh | Chỉ có upload ảnh | Không có xử lý đính kèm nhanh | Không có upload trong form nhanh | Hide nút trống, giữ mở trình soạn đầy đủ |
| PostEditor, CompleteProfile, EditProfile | Tải ảnh bìa/avatar | POST `/media/images` | Có, active kể cả trước khi xong hồ sơ | Multipart JPEG/PNG → URL filesystem | Keep, gửi URL khi lưu. Không quảng bá R2 trực tiếp |
| PostList, CreatePostPage | Gửi bài nhanh hoặc qua `/create`, `/post/create` | POST `/posts` | Có, TV | Tiêu đề, nội dung, thẻ, ảnh tùy chọn → PostResponse | Keep, phân biệt pending và active |
| PostEditor | Xem trước nội dung và ảnh | Không cần | Client | Draft | Keep |
| PostCard | Mở bài, xem thẻ, lượt xem và điểm | GET `/feed` | Có, TV | Các trường PostResponse | Keep dữ liệu API, bỏ nhãn wireframe và số đếm lưu cục bộ gây nhầm |
| PostDetailPage, edit, share | Xem bài gốc | GET `/posts/{id}` | Có, TV có quyền xem | ID → PostResponse | Keep, lỗi tải có thử lại |
| PostDetail, FeedPage, PostList | Mở thẻ trong bài, lọc theo URL | GET `/tags`, GET `/feed` | Có, TV | Tên thẻ trong PostResponse → slug danh mục → PostListResponse | Keep. TG-01 dùng chung danh sách cho `/tags/[slug]` và Feed, báo rõ khi thẻ không tồn tại |
| PostDetailPage | Ghi lượt xem | POST `/posts/{id}/views` | Có, TV có quyền xem | ID → 204 | Keep một lần khi mở, không tự tăng số hiển thị |
| EditPostPage | Sửa, xóa | PATCH, DELETE `/posts/{id}` | Có, UI tác giả | UpdatePostRequest → PostResponse hoặc DELETE → 204 | Keep. Backend chặn TV thường xóa bài có bình luận active |
| PurePostActions | Like, bỏ like | PUT, DELETE `/posts/{id}/likes/me` | Có, TV có quyền xem | ID → LikeResponse hoặc 204 | Keep, đợi API trước khi đổi trạng thái và báo thành công |
| PurePostActions | Lưu, bỏ lưu | PUT, DELETE `/posts/{id}/bookmarks/me` | Có, TV có quyền xem | ID → BookmarkResponse hoặc 204 | Keep, áp dụng trên feed và chi tiết |
| PurePostActions, SharePage | Mở form và chia sẻ | POST `/posts/{id}/shares` | Có, TV có quyền xem | Caption → post_id, original_post_id | Keep, mở bài mới sau 201 |
| CommentSection, CommentItem | Đọc, bình luận, trả lời | GET, POST `/posts/{id}/comments` | Có, TV có quyền xem | ID → cây CommentResponse[], content và parent_id tùy chọn → CommentResponse | Keep, phân biệt lỗi tải với danh sách rỗng |
| CommentItem | Like bình luận | Không | Không | Trước đây chỉ đổi state | Hide |
| ReportDialog | Báo cáo bài hoặc bình luận | POST `/posts/{id}/reports`, POST `/posts/{id}/comments/{cid}/reports` | Có, TV có quyền xem | Reason và details → ReportResponse | Keep, xử lý báo trùng |
| RelatedPosts | Mở bài tương tự | GET `/recommendations/posts/{id}/similar` | Có, TV | ID, limit, min_similarity → SimilarPostListResponse | Keep. Lỗi cho thử lại, không gắn nhãn tương tự lên feed thường |
| Rightbar, ForumProvider, PostActions legacy | Gợi ý và tương tác từ seed | Không có consumer này | Không tồn tại trên nhánh gốc | Không tìm thấy store/seed, PostActions xuất PurePostActions | Không tạo lại. Các API recommendation khác có router riêng |
| ProfileHeader, AuthorCard, Profile | Đọc hồ sơ, bài, hoạt động | GET `/users/by-username/{username}` và hậu tố `/posts`, `/comments` | Có, TV | Username → public profile, UserPostResponse[], UserCommentResponse[] | Keep, không giả số follower nếu tải lỗi |
| CurrentUserProfile, Profile, EditProfile | Đọc và sửa hồ sơ | GET, PATCH `/users/me` | Có, TV, chính mình | Dữ liệu cá nhân và sở thích → CurrentUserProfileResponse | Keep |
| Sidebar, ProfileTabs | Mở bài đã lưu | GET `/users/me/bookmarks` | Có, TV, chính mình | UserPostResponse[] | Replace link chung bằng `?tab=bookmarks`, hỗ trợ Back, ẩn tab của người khác |
| FollowButton | Theo dõi, bỏ theo dõi | PUT, DELETE `/users/{id}/followers/me` | Có, TV khác người đích | ID → FollowResponse hoặc 204 | Keep, không đổi cục bộ khi thiếu ID hay API lỗi |
| Topbar, NotificationMenu | Đọc danh sách thông báo | GET `/notifications` | Có, TV, chính mình | unread_only → NotificationResponse[] | Keep khi mở menu, không hứa realtime |
| Topbar, NotificationMenu | Đánh dấu đã đọc, xóa thông báo đã đọc | PUT `/notifications/{id}/read`, DELETE `/notifications/{id}` | Có, TV, chính mình | ID → NotificationResponse hoặc 204 | Keep, cập nhật sau phản hồi, lỗi có tải lại |
| Dashboard | Xem thống kê | GET `/admin/analytics/overview` | Có, Admin | AdminAnalyticsResponse | Replace StatsCards và ModernTable mẫu bằng dữ liệu thật, không giả 0 khi lỗi |
| Dashboard | Tìm, lọc, phân trang người dùng | GET `/admin/users` | Có, Admin | search, status_filter, page, page_size → AdminUsersListResponse | Keep |
| Dashboard | Khóa, mở khóa | PUT, DELETE `/admin/users/{id}/ban` | Có, Admin | ID và lý do tùy chọn → AdminUserResponse | Keep |
| Dashboard | Lọc, phân trang và xử lý report | GET `/admin/reports`, PUT `/admin/reports/{id}/moderation` | Có, Admin | Lọc trạng thái, trang → AdminReportsListResponse. status, action → ReportResponse | Keep Reviewed, Dismiss, Resolve, ẩn nội dung hoặc khóa tác giả |
| Dashboard | Phân trang, duyệt hoặc từ chối bài | GET `/admin/posts/pending`, PUT `/admin/posts/{id}/moderation` | Có, Admin | Trang → AdminPostsListResponse. active/rejected → AdminPostModerationResponse | Keep |
| Dashboard | Nhờ AI xem trước bài chờ duyệt | POST `/ai/posts/{id}/moderation-suggestions` | Có, Admin, mặc định tắt | Ngôn ngữ → tóm tắt và các chỗ cần chú ý | Ẩn mặc định. Chỉ hiện khi build với `NEXT_PUBLIC_AI_MODERATION_ENABLED=true`. Chỉ là gợi ý, admin tự quyết định |

## Kiểm tra hồi quy

Chạy `npm run test:contract` từ `frontend`. Với dữ liệu thử tách biệt, mở landing, URL xác minh cũ, feed, bài viết, hồ sơ của mình và người khác, trình soạn và dashboard. Đối chiếu bảng trên ở viewport desktop và mobile. Với lỗi 503, kiểm tra trạng thái trước/sau thao tác và thử lại khi API phục hồi. Xác nhận một bài pending không xuất hiện trên feed công khai trước khi duyệt. Ghi bằng chứng môi trường và phạm vi đã chạy trong PR.
