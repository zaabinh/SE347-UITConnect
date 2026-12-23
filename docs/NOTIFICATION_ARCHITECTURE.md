# Notification Trigger Audit & Architecture Design (`NT-01` / `#8`)

Mục tiêu tài liệu: Kiểm kê toàn bộ trigger thông báo/email hiện có trong codebase, chuẩn hóa Notification Matrix, và thiết kế kiến trúc tổng thể cho In-App, Email và Realtime dựa trên bảng `notifications`, `outbox_events` và các module hiện hành.

Giới hạn phạm vi:
- Không triển khai lại Resend sender (`backend/app/modules/auth/email_service.py`) hoặc Outbox Worker (`backend/app/db/outbox.py`, `backend/scripts/outbox_worker.py`).
- Không mở rộng WebSocket sang Online Presence hoặc Direct Messaging.
- Không tạo tài liệu API cạnh tranh; toàn bộ endpoint mapping được đồng bộ vào [`docs/API_ENDPOINTS.md`](./API_ENDPOINTS.md).

## 1. Kết quả Audit Codebase Thực Tế

### 1.1. Tổng quan nền tảng hiện có
- In-App Persistence: Bảng `notifications` ([`notifications/models.py`](../backend/app/modules/notifications/models.py)), helper `create_notification`, `notify_admins`, `notify_followers` ([`notifications/service.py`](../backend/app/modules/notifications/service.py)), REST endpoints tại [`notifications/router.py`](../backend/app/modules/notifications/router.py).
- Outbox & Email Sender: Bảng `outbox_events`, `enqueue_email`, `OutboxRepository`, `dispatch_one` ([`db/outbox.py`](../backend/app/db/outbox.py)), worker [`scripts/outbox_worker.py`](../backend/scripts/outbox_worker.py), và Resend HTTP sender [`auth/email_service.py`](../backend/app/modules/auth/email_service.py).
- Transaction Ownership: Các luồng ghi nghiệp vụ dùng chung `with UnitOfWork(db):` ([`db/uow.py`](../backend/app/db/uow.py)).

### 1.2. Các vấn đề & lỗ hổng phát hiện khi Audit Call Sites

| Nhóm vấn đề | Vị trí thực tế trong code | Chi tiết phát hiện | Mức độ |
|---|---|---|---|
| Trigger bị vô hiệu / dead code | [`auth/application.py`](../backend/app/modules/auth/application.py#L52-L70), [`auth/router.py`](../backend/app/modules/auth/router.py#L81-L88), [`auth/service.py`](../backend/app/modules/auth/service.py#L16-L36) | `register()` đặt `is_verified=True` ngay; `POST /auth/verify-email` và `/auth/resend-verification` trả về thông báo tạm tắt; `create_email_verification_token()` và `send_verification_email()` chưa được gọi ở runtime. | High |
| Thiếu Security Alerts | [`auth/application.py`](../backend/app/modules/auth/application.py#L72-L150) | `reset_password()` thu hồi toàn bộ `AuthSession` nhưng không gửi email cảnh báo đổi mật khẩu; `login()` / `google_callback()` ghi `ip_address` và `user_agent` vào `AuthSession` nhưng chưa có cơ chế cảnh báo đăng nhập mới/bất thường. | High |
| User bị ban không thể đọc thông báo ban | [`moderation/application.py`](../backend/app/modules/moderation/application.py#L49-L88), [`auth/dependencies.py`](../backend/app/modules/auth/dependencies.py#L38-L39) | `ban_user()` và `_ban_author()` chỉ tạo in-app notification (`account_status`), nhưng `get_current_user` chặn mọi request của user bị ban bằng HTTP `403`. Người bị ban không bao giờ xem được thông báo in-app này nếu không gửi Email. | Critical |
| Gửi trùng 2 notification cho 1 hành động | [`comments/application.py`](../backend/app/modules/comments/application.py#L31-L34) | Khi user B reply bình luận của chính tác giả bài viết A (`post.user_id == parent_comment.user_id != actor_id`), hàm tạo cả notification `comment` và notification `reply` cho cùng user A trong 1 request. | High |
| Gửi trùng / sai thứ tự trạng thái khi share | [`posts/application.py`](../backend/app/modules/posts/application.py#L154-L174), [`posts/domain.py`](../backend/app/modules/posts/domain.py#L66-L78) | (1) User thường share bài tạo `shared_post` với `status='pending'` nhưng không gọi `notify_admins` (`post_pending`), lại gửi ngay `post_share` cho tác giả gốc trước khi bài share được duyệt; (2) Nếu tác giả gốc follow admin vừa share, tác giả gốc nhận cả `new_post` và `post_share`. | High |
| Thiếu trigger khi sửa bài quay về `pending` | [`posts/application.py`](../backend/app/modules/posts/application.py#L99-L107), [`posts/domain.py`](../backend/app/modules/posts/domain.py#L62-L63) | Khi user thường sửa bài viết, `domain.apply_update` đổi `post.status = 'pending'` nhưng `update_post()` không gọi `notify_admins` (`post_pending`). | Medium |
| Thiếu Deduplication (spam toggle) | [`posts/application.py`](../backend/app/modules/posts/application.py#L125-L139), [`users/application.py`](../backend/app/modules/users/application.py#L121-L139) | Like/Unlike/Like hoặc Follow/Unfollow/Follow liên tục tạo ra hàng loạt bản ghi notification giống nhau cho cùng `(user_id, actor_id, type, target_id)`. | Medium |
| Thiếu kiểm tra trạng thái target & recipient | [`posts/application.py`](../backend/app/modules/posts/application.py#L125-L174), [`comments/application.py`](../backend/app/modules/comments/application.py#L22-L39), [`notifications/service.py`](../backend/app/modules/notifications/service.py#L64-L89) | (1) `toggle_like`, `share_post`, `create_comment` không kiểm tra `post.status == 'active'` / `parent_comment.status == 'active'`; (2) `notify_followers` không lọc follower có `User.status == 'active'`; (3) `follow_user` không kiểm tra `target_user.status == 'active'`; (4) `approve_post` / `reject_post` không chặn double-approve/double-reject khi post không ở trạng thái `pending`. | High |
| Thiếu `comment_id` hoặc trỏ sai `comment_id` | [`comments/application.py`](../backend/app/modules/comments/application.py#L31-L36) | Notification `comment` không truyền `comment_id` (`None`), notification `reply` truyền `parent_comment.id` thay vì `comment.id` của reply mới (do `repo.flush()` đặt ở dòng 35, sau khi tạo notification). | Medium |
| Rò rỉ thông tin / phiền nhiễu trước kiểm duyệt | [`posts/application.py`](../backend/app/modules/posts/application.py#L194-L199), [`comments/application.py`](../backend/app/modules/comments/application.py#L58-L59) | `report_post` và `report_comment` tạo notification `post_reported` / `comment_reported` kèm `report_id` cho tác giả ngay khi report mới gửi, trước khi admin xác minh. | Medium |
| Transaction Guard & Fan-out Boundary | [`notifications/service.py`](../backend/app/modules/notifications/service.py), [`db/outbox.py`](../backend/app/db/outbox.py#L36-L42) | `enqueue_email` có kiểm tra `db.info.get('unit_of_work')`, nhưng `create_notification` / `notify_admins` / `notify_followers` chưa có guard này. Ngoài ra `notify_followers` ghi N row đồng bộ trong request UoW (dễ nghẽn khi nhiều follower). | Medium |
| Admin nhận notification từ report do chính admin tạo | [`notifications/service.py`](../backend/app/modules/notifications/service.py#L32-L61), [`posts/application.py`](../backend/app/modules/posts/application.py#L177-L201), [`comments/application.py`](../backend/app/modules/comments/application.py#L49-L62) | `notify_admins()` gửi tới mọi admin active nhưng không loại `actor_id`; nếu admin gửi report, admin đó cũng nhận notification report của chính mình. Đây là sai khác với self-exclusion policy đề xuất. | Medium |
| Giới hạn Schema & Read API hiện tại | [`notifications/models.py`](../backend/app/modules/notifications/models.py), [`alembic/baseline.sql`](../backend/alembic/baseline.sql#L63-L76), [`notifications/repository.py`](../backend/app/modules/notifications/repository.py) | (1) Cột `title` (`varchar(255)`) và `message` (`varchar(MAX)`) không dùng `Unicode`/`UnicodeText` (`nvarchar`) trong SQL Server baseline -> nguy cơ lỗi dấu tiếng Việt; (2) `GET /users/me/notifications` không có pagination (`limit`/`cursor`), thiếu `unread_count` và `mark-all-read`; (3) Chưa có liên kết giữa bảng `notifications` và `outbox_events` cho Email/Realtime. | High |

## 2. Phân loại Kênh: Transactional/Security Email vs Community Notifications

Để đảm bảo tuân thủ quy định vận hành và tùy chọn người dùng (`ST-02`), toàn bộ thông báo được chia thành 2 lớp tách biệt:

| Tiêu chí | Lớp 1: Transactional / Security Email | Lớp 2: Community & Moderation Notifications |
|---|---|---|
| Mục đích | Xác thực danh tính, khôi phục tài khoản, cảnh báo bảo mật, thông báo cưỡng chế/khóa tài khoản | Tương tác cộng đồng (like, comment, reply, follow, share, bài mới) & cập nhật kiểm duyệt nội dung |
| Ví dụ sự kiện | `auth.email_verification`, `auth.password_reset`, `auth.password_changed`, `auth.new_device_login`, `moderation.account_banned`, `moderation.account_unbanned` | `post.liked`, `post.shared`, `post.new_from_following`, `comment.created`, `comment.replied`, `user.followed`, `moderation.post_approved`, `moderation.post_rejected`, `moderation.report_reviewed` |
| Bắt buộc gửi (Preference) | Không cho phép tắt (`locked = true`) với Email bảo mật/giao dịch thiết yếu | Cho phép cấu hình (`in_app`, `email`, `realtime`) qua `ST-02` |
| Quan hệ với `notifications` table | Verification & Password Reset không tạo notification record in-app (chỉ gửi Email qua Outbox). Security Alert & Account Status có thể tạo in-app record song song với Email (nhưng Email vẫn là kênh bắt buộc vì user bị ban không vào được in-app). | Luôn tạo `notifications` record làm nguồn chân lý (source of truth) nếu bật `in_app`; Email & Realtime chỉ là kênh phân phối bổ sung, không thay thế notification record. |

## 3. Notification Matrix (Toàn bộ Trigger đã tìm thấy & Đề xuất)

Quy ước Status:
- `implemented`: Đã có call site tạo notification hoặc enqueue email trong code hiện tại.
- `missing`: Đã có hạ tầng/luồng nghiệp vụ liên quan hoặc helper nhưng chưa gọi ở runtime, hoặc thiếu ở nhánh nghiệp vụ bắt buộc.
- `proposed`: Đề xuất bổ sung để hoàn thiện trải nghiệm sản phẩm và bảo mật.

`implemented` xác nhận trigger tạo in-app record hoặc enqueue email đã có trong code. Realtime transport hiện đã phát event cho notification records và live post events; email community/preference dispatch vẫn chưa triển khai. Template ID/deep link trong matrix vẫn là hợp đồng đề xuất.

### 3.1. Nhóm A — Transactional & Security

| Event Key | Status | Trigger Condition & Code Source | Recipient | Channel | Priority | Template ID | Preference Behavior | Deduplication Rule | Deep Link |
|---|---|---|---|---|---|---|---|---|---|
| `auth.email_verification` | `missing` (helper có sẵn, endpoint đang tắt) | Khi user local đăng ký mới hoặc yêu cầu gửi lại xác thực ([`auth/service.py`](../backend/app/modules/auth/service.py#L29-L36), [`auth/router.py`](../backend/app/modules/auth/router.py#L81-L88)) | User đăng ký (`email` đích) | Email only (không lưu in-app) | `critical` | `tpl_auth_verify_email_v1` | Locked (không cho tắt) | Rate-limit 60s/user; hủy token cũ khi cấp token mới; Outbox `Idempotency-Key = event.id` | `/verify-email?token={token}` |
| `auth.password_reset` | `implemented` | User gọi `POST /auth/forgot-password` và `should_reset_password(user)` đạt ([`auth/application.py`](../backend/app/modules/auth/application.py#L134-L140)) | User sở hữu `email` | Email only (không lưu in-app) | `critical` | `tpl_auth_password_reset_v1` | Locked (không cho tắt) | Hủy unused reset token cũ trong UoW; TTL check 30 phút trước khi worker gửi; `Idempotency-Key = event.id` | `/reset-password?token={token}` |
| `auth.password_changed` | `missing` | Sau khi `reset_password()` thành công (hoặc đổi mật khẩu) và thu hồi sessions ([`auth/application.py`](../backend/app/modules/auth/application.py#L142-L150)) | Chủ tài khoản (`user.id`) | Email + In-App | `critical` | `tpl_auth_password_changed_v1` | Locked Email; In-App locked | 1 event per `reset_password` transaction (`dedup_key = auth.pwd_changed:{user_id}:{tx_ts_minute}`) | `/settings/security` |
| `auth.new_device_login` | `proposed` | Đăng nhập thành công từ `(ip_address, user_agent)` mới chưa từng có trong `auth_sessions` ([`auth/application.py`](../backend/app/modules/auth/application.py#L72-L107)) | Chủ tài khoản (`user.id`) | Email + In-App | `high` | `tpl_auth_new_login_v1` | Locked Email (hoặc configurable mức bảo mật tùy policy team); In-App bật mặc định | `auth.login_alert:{user_id}:{ip_hash}:{ua_hash}` cửa sổ 24h | `/settings/security` |
| `moderation.account_banned` | `implemented` (in-app) / `missing` (email) | Admin gọi `ban_user()` hoặc `moderate_report()` với action ban ([`moderation/application.py`](../backend/app/modules/moderation/application.py#L49-L88)) | User bị khóa (`user.id`) | Email (bắt buộc) + In-App | `critical` | `tpl_mod_account_banned_v1` | Locked Email (user bị ban bị chặn 403 ở API nên Email là kênh duy nhất tới được) | `mod.ban:{user_id}:{audit_log_id}` | `/support/account-status` (hoặc trang thông báo static) |
| `moderation.account_unbanned` | `implemented` (in-app) / `missing` (email) | Admin gọi `unban_user()` ([`moderation/application.py`](../backend/app/modules/moderation/application.py#L64-L76)) | User được mở khóa (`user.id`) | Email + In-App + Realtime | `high` | `tpl_mod_account_unbanned_v1` | Locked Email | `mod.unban:{user_id}:{audit_log_id}` | `/feed` |

### 3.2. Nhóm B — Community & Moderation

| Event Key | Legacy `type` | Status | Trigger Condition & Code Source | Recipient | Channel | Priority | Template ID | Preference Behavior | Deduplication Rule | Deep Link |
|---|---|---|---|---|---|---|---|---|---|---|
| `post.liked` | `post_like` | `implemented` | User like bài viết trong `toggle_like()` ([`posts/application.py`](../backend/app/modules/posts/application.py#L125-L139)) | Tác giả bài viết (`post.user_id != actor_id`, `active`) | In-App + Realtime (Email: tắt mặc định) | `low` | `tpl_post_liked_v1` | Configurable per-channel (`in_app`: ON, `realtime`: ON, `email`: OFF) | `post.like:{post_id}:{actor_id}:{recipient_id}` — collapse trong cửa sổ 24h (hoặc upsert timestamp nếu unlike rồi like lại) | `/post/{post_id}` |
| `comment.created` | `comment` | `implemented` | User bình luận gốc (hoặc reply trên bài người khác) trong `create_comment()` ([`comments/application.py`](../backend/app/modules/comments/application.py#L22-L39)) | Tác giả bài viết (`post.user_id != actor_id`, `active`) — không gửi nếu đã nhận `comment.replied` cùng lúc | In-App + Realtime + Email (opt-out) | `normal` | `tpl_comment_created_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: ON/Digest) | `comment.created:{comment_id}:{recipient_id}` | `/post/{post_id}#comment-{comment_id}` |
| `comment.replied` | `reply` | `implemented` | User reply một bình luận cha (`parent_id != None`) trong `create_comment()` ([`comments/application.py`](../backend/app/modules/comments/application.py#L33-L34)) | Tác giả bình luận cha (`parent_comment.user_id != actor_id`, `active`) | In-App + Realtime + Email (opt-out) | `normal` | `tpl_comment_replied_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: ON/Digest) | `comment.replied:{comment_id}:{recipient_id}` | `/post/{post_id}#comment-{comment_id}` |
| `post.shared` | `post_share` | `implemented` (cần sửa điều kiện pending) | User share bài viết ([`posts/application.py`](../backend/app/modules/posts/application.py#L154-L174)) — chỉ nên bắn khi `shared_post.status == 'active'` | Tác giả bài gốc (`post.user_id != actor_id`, `active`); tránh trùng nếu cũng là follower | In-App + Realtime (Email: OFF mặc định) | `normal` | `tpl_post_shared_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: OFF) | `post.shared:{post_id}:{shared_post_id}:{recipient_id}` | `/post/{shared_post_id}` |
| `post.new_from_following` | `new_post` | `implemented` | Tác giả đăng bài `active` (admin) / được `approve_post()` / share bài `active` ([`posts/application.py`](../backend/app/modules/posts/application.py#L62-L67), [`moderation/application.py`](../backend/app/modules/moderation/application.py#L166-L171)) | Các follower `active` của tác giả (`follower_id != author_id`, loại trừ nếu đã nhận `post.shared`) | In-App + Realtime (Email: OFF mặc định) | `low` | `tpl_post_new_following_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: OFF) | `post.following:{post_id}:{recipient_id}` | `/post/{post_id}` |
| `user.followed` | `follow` | `implemented` | User nhấn follow user khác ([`users/application.py`](../backend/app/modules/users/application.py#L121-L139)) | Người được follow (`target_user.id != actor_id`, `active`) | In-App + Realtime (Email: OFF mặc định) | `low` | `tpl_user_followed_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: OFF) | `user.follow:{actor_id}:{recipient_id}` — collapse 24h chống unfollow/follow spam | `/profile/{actor_username}` |
| `moderation.post_pending_admin` | `post_pending` | `implemented` (thiếu lúc edit & share pending) | User thường tạo bài mới ([`posts/application.py`](../backend/app/modules/posts/application.py#L56-L61)); thiếu khi `update_post` hoặc `share_post` đưa bài về `pending` | Tất cả Admin `active` (`admin.id != actor_id`) | In-App + Realtime (Email: OFF, dùng queue admin) | `normal` | `tpl_admin_post_pending_v1` | Configurable cho Admin (`in_app`: ON, `realtime`: ON, `email`: OFF) | `mod.post_pending:{post_id}:{admin_id}` (collapse nếu sửa nhiều lần khi vẫn đang `pending`) | `/admin/posts/pending` |
| `moderation.post_approved` | `post_approved` | `implemented` | Admin gọi `approve_post()` từ trạng thái `pending` ([`moderation/application.py`](../backend/app/modules/moderation/application.py#L145-L171)) | Tác giả bài viết (`post.user_id != admin_id`, `active`) | In-App + Realtime + Email (opt-out) | `high` | `tpl_mod_post_approved_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: ON) | `mod.post_approved:{post_id}:{recipient_id}` | `/post/{post_id}` |
| `moderation.post_rejected` | `post_rejected` | `implemented` | Admin gọi `reject_post()` từ trạng thái `pending` ([`moderation/application.py`](../backend/app/modules/moderation/application.py#L174-L185)) | Tác giả bài viết (`post.user_id != admin_id`, `active`) | In-App + Realtime + Email (opt-out) | `high` | `tpl_mod_post_rejected_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: ON) | `mod.post_rejected:{post_id}:{recipient_id}` | `/profile/{author_username}` (hoặc `/post/{post_id}`) |
| `moderation.post_removed_or_hidden` | `post_moderation` | `implemented` | Admin `delete_post()` hoặc `moderate_report()` với `hide_post` ([`posts/application.py`](../backend/app/modules/posts/application.py#L115-L120), [`moderation/application.py`](../backend/app/modules/moderation/application.py#L102-L107)) | Tác giả bài viết (`post.user_id != admin_id`) | In-App + Realtime + Email (recommended ON) | `high` | `tpl_mod_post_removed_v1` | In-App locked (policy minh bạch kiểm duyệt); Email opt-out | `mod.post_hidden:{post_id}:{report_id_or_delete}` | `/notifications` |
| `moderation.comment_hidden` | `comment_moderation` | `implemented` | Admin `moderate_report()` với `hide_comment` ([`moderation/application.py`](../backend/app/modules/moderation/application.py#L112-L117)) | Tác giả bình luận (`comment.user_id != admin_id`) | In-App + Realtime + Email (opt-out) | `high` | `tpl_mod_comment_hidden_v1` | In-App locked; Email opt-out | `mod.comment_hidden:{comment_id}:{report_id}` | `/post/{post_id}` |
| `moderation.content_reported_admin` | `post_report`, `comment_report` | `implemented` (cần loại trừ actor nếu actor là admin) | User gửi report bài viết hoặc bình luận ([`posts/application.py`](../backend/app/modules/posts/application.py#L189-L192), [`comments/application.py`](../backend/app/modules/comments/application.py#L57)) | Mọi Admin active; hiện chưa loại trừ reporter admin | In-App hiện tại; Realtime planned | `high` | `tpl_admin_report_new_v1` | Configurable cho Admin (`in_app`: ON, `realtime`: ON, `email`: OFF) | `mod.report_new:{report_id}:{admin_id}` | `/admin/reports` |
| `moderation.content_reported_owner` | `post_reported`, `comment_reported` | `implemented` (đề xuất điều chỉnh/bỏ) | Đang bắn ngay khi có user report ([`posts/application.py`](../backend/app/modules/posts/application.py#L193-L199), [`comments/application.py`](../backend/app/modules/comments/application.py#L58-L59)) | Tác giả nội dung bị report | Đề xuất tắt hoặc chỉ giữ In-App không kèm `report_id` (chờ admin duyệt mới báo `post_moderation`) | `low` | `tpl_mod_under_review_v1` | Nếu giữ: Configurable (`in_app`: ON, `email`: OFF) | `mod.reported_owner:{target_type}:{target_id}` (chỉ báo 1 lần dù nhiều người report) | `/post/{post_id}` |
| `moderation.report_reviewed` | `report_update` | `implemented` (mọi lần review, không chỉ resolved) | Admin gọi `moderate_report()` với status được chấp nhận, gồm `reviewed`, `dismissed`, `resolved` ([`moderation/application.py`](../backend/app/modules/moderation/application.py#L134-L139)) | Người gửi report nếu có; hiện chưa loại trừ trường hợp `reporter_id == admin_id` | In-App hiện tại; Realtime planned (Email: OFF mặc định) | `normal` | `tpl_mod_report_updated_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: OFF) | `mod.report_reviewed:{report_id}:{status}` | `/notifications` |
| `comment.mentioned` | (chưa có) | `proposed` | Nhắc `@username` trong bài viết hoặc bình luận | User được nhắc (`mentioned_id != actor_id`, `active`, có quyền xem bài) | In-App + Realtime + Email (opt-out) | `normal` | `tpl_comment_mentioned_v1` | Configurable (`in_app`: ON, `realtime`: ON, `email`: OFF) | `mention:{target_type}:{target_id}:{recipient_id}` | `/post/{post_id}#comment-{comment_id}` |

## 4. Kiến trúc Tổng thể & Sơ đồ Luồng Dữ Liệu

### 4.1. Component Architecture (Current vs Planned)

```mermaid
flowchart TD
    subgraph Producers["Business Modules (API Process)"]
        AUTH["Auth Module"]
        POSTS["Posts Module"]
        COMMENTS["Comments Module"]
        USERS["Users & Follow Module"]
        MOD["Moderation / Admin Module"]
    end

    subgraph Transaction["Atomic DB Transaction (UnitOfWork)"]
        BIZ["Business Tables (posts, comments, reports, tokens)"]
        NSTORE["notifications Table (In-App Source of Truth)"]
        PREF["notification_preferences Table (ST-02 Planned)"]
        OUTBOX["outbox_events Table (Current: email.send | Planned: notification.dispatch)"]
    end

    subgraph Worker["Outbox Worker Process (scripts/outbox_worker.py)"]
        CLAIM["OutboxRepository.claim & finish (Lease 5m, 8 Retries)"]
        DISPATCH["Event Dispatcher & Preference Evaluator (Planned Extension)"]
        EMAIL_ADAPTER["Resend Adapter (Current: auth/email_service.py)"]
        RT_PUB["Realtime Publisher -> Redis Pub/Sub (optional, implemented)"]
    end

    subgraph Delivery["Client & External Delivery"]
        RESEND["Resend Email API"]
        REST["REST API (/users/me/notifications - Current)"]
        WS["WebSocket Gateway + ConnectionManager (implemented)"]
        CLIENT["Frontend Web App"]
    end

    AUTH & POSTS & COMMENTS & USERS & MOD -->|"1. Business writes in UoW (current)"| BIZ
    POSTS & COMMENTS & USERS & MOD -->|"2. Persist selected In-App records (current call sites)"| NSTORE
    AUTH -.->|"email.send: password reset (current)"| OUTBOX
    POSTS -.->|"notification.dispatch (planned)"| OUTBOX
    COMMENTS -.->|"notification.dispatch (planned)"| OUTBOX
    USERS -.->|"notification.dispatch (planned)"| OUTBOX
    MOD -.->|"notification.dispatch (planned)"| OUTBOX

    OUTBOX -->|"4. Poll / Claim outside tx"| CLAIM
    CLAIM --> DISPATCH
    DISPATCH -.->|"Check user preferences"| PREF
    DISPATCH -->|"Channel = Email"| EMAIL_ADAPTER --> RESEND
    DISPATCH -.->|"Community email dispatch (planned)"| EMAIL_ADAPTER
    POSTS & COMMENTS & USERS & MOD -->|"Post-commit live events"| RT_PUB --> WS
    NSTORE -->|"Current REST Fetch / Read / Delete"| REST --> CLIENT
    NSTORE -.->|"Pagination / missed-event resync (planned)"| REST
    WS -->|"Push notification + live post event frames"| CLIENT
```

### 4.2. Sequence Diagram — Community Email (Target Design)

Luồng dưới đây mô tả community email qua outbox ở thiết kế đích. Hiện notification rows đã được lưu cùng transaction; `UnitOfWork.after_commit` phát WebSocket best-effort sau commit. `notification.dispatch` và email community chưa được triển khai.

```mermaid
sequenceDiagram
    autonumber
    participant Client as Frontend Client
    participant API as FastAPI Application (posts/comments/mod)
    participant UoW as UnitOfWork (SQLAlchemy DB)
    participant Worker as Outbox Worker (outbox_worker.py)
    participant Pref as Preference & Permission Resolver
    participant Resend as Resend Email API
    participant Broker as Pub/Sub + WS Gateway (Planned)

    Client->>API: POST /api/posts/{id}/comments
    API->>UoW: Begin Transaction
    API->>UoW: Insert Comment + flush() -> comment.id
    API->>Pref: Resolve recipients (exclude actor, check active & dedup)
    API->>UoW: Insert Notification row (in-app source of truth)
    API->>UoW: Insert OutboxEvent (event_type="notification.dispatch", schema_version=1)
    API->>UoW: Commit Transaction
    API-->>Client: 201 Created (CommentResponse)

    Note over Worker,Broker: Delivery chạy hoàn toàn ngoài transaction nghiệp vụ
    Worker->>UoW: claim() -> lock_token + lease 5 phút
    Worker->>Pref: Re-check target visibility + User Preferences (ST-02)
    alt Channel Email enabled
        Worker->>Resend: POST /emails (Idempotency-Key = outbox_event.id)
        Resend-->>Worker: 200 OK (message id)
    end
    alt Channel Realtime enabled (Planned)
        Worker->>Broker: Publish notification.created (user_id, payload)
        Broker-->>Client: WS push event (nếu client đang online)
    end
    Worker->>UoW: finish() -> status="processed", clear sensitive payload
```

### 4.3. Sequence Diagram — Transactional / Security Email (Verification, Reset Password, Ban Notice)

```mermaid
sequenceDiagram
    autonumber
    participant User as User / Admin
    participant API as Auth / Moderation API
    participant UoW as UnitOfWork (DB)
    participant Worker as Outbox Worker
    participant Resend as Resend API

    User->>API: POST /auth/forgot-password (ban notice là target design)
    API->>UoW: Begin Transaction
    API->>UoW: Lưu PasswordResetToken (hoặc User.status="banned" + AuditLog)
    opt Chỉ tạo In-App khi policy yêu cầu (vd: account_banned, password_changed)
        API->>UoW: Insert Notification row
    end
    API->>UoW: Enqueue email.send (password reset current; ban email planned)
    API->>UoW: Commit Transaction
    API-->>User: 200 OK

    Worker->>UoW: claim()
    Worker->>UoW: Kiểm tra token chưa hết hạn/chưa used (với reset/verify email)
    Worker->>Resend: Send Email (Idempotency-Key = outbox_event.id)
    Resend-->>Worker: Ack
    Worker->>UoW: finish() -> status="processed", xóa payload (chứa token nhạy cảm)
```

## 5. Thiết kế Chi tiết Contracts, Registry, Permissions & Reliability

### 5.1. Event Schema & Versioning (trên `outbox_events`)
Hiện tại `OutboxEvent.payload` ([`db/outbox.py`](../backend/app/db/outbox.py#L36-L42)) đang lưu JSON phẳng `{"recipient", "subject", "body"}` cho `event_type = "email.send"`. Để hỗ trợ đa kênh, template contract với Thiện/Đăng và nâng cấp schema an toàn, chuẩn hóa envelope như sau:

```json
{
  "schema_version": 1,
  "event_id": "uuid-v4-same-as-outbox-id",
  "event_type": "notification.dispatch",
  "notification_type": "comment.replied",
  "category": "community",
  "occurred_at": "2026-12-15T14:30:00Z",
  "dedup_key": "comment.replied:452:user-uuid",
  "actor_id": "actor-uuid",
  "recipient_ids": ["recipient-uuid"],
  "entity_refs": {
    "post_id": 10,
    "comment_id": 452,
    "report_id": null,
    "notification_id": 981
  },
  "template": {
    "id": "tpl_comment_replied_v1",
    "variables": {
      "actor_username": "minh",
      "post_title": "Kinh nghiem SE347",
      "excerpt": "Cam on ban...",
      "deep_link": "/post/10#comment-452"
    }
  },
  "delivery_hints": {
    "priority": "normal",
    "bypass_preferences": false,
    "channels": ["in_app", "realtime", "email"]
  }
}
```

Quy tắc Versioning & Tương thích ngược:
1. Worker hỗ trợ song song `event_type = "email.send"` (legacy của `forgot_password` hiện tại) và `event_type = "notification.dispatch"` (mới).
2. Mọi thay đổi trong cùng `schema_version` chỉ được additive (thêm field optional với default). Breaking change bắt buộc tăng `schema_version = 2` và giữ handler cho `v1` đến khi toàn bộ event `v1` trong `outbox_events` xử lý xong.
3. Không lưu raw password/secret vào payload; các event chứa reset/verification token phải được xóa payload sau `processed` (đã có ở `OutboxRepository.finish`) và kiểm tra `expires_at` / `used_at` trước khi worker gửi lại.

### 5.2. Notification Type Registry (Single Source of Truth)
Đề xuất khai báo tập trung (ví dụ `NotificationRegistry` trong module `notifications`) để tránh hard-code chuỗi `title`, `type`, `channel` rải rác ở `posts`, `comments`, `moderation`:

- Mỗi entry định nghĩa:
  - `event_key`: ví dụ `comment.replied` (và `legacy_type`: `reply` để giữ tương thích frontend hiện tại đang đọc `NotificationItem.type`).
  - `category`: `transactional` | `security` | `community` | `moderation`.
  - `priority`: `critical` | `high` | `normal` | `low`.
  - `default_channels`: `{in_app, realtime, email}`.
  - `locked_channels`: danh sách kênh user không được phép tắt (ví dụ `email` với `auth.*`, `moderation.account_banned`).
  - `template_id` + `deep_link_builder(entity_refs)`.
  - `dedup_window_seconds`: thời gian gộp/chống spam (0 = không gộp theo thời gian, hoặc >0 = gộp theo `dedup_key`).

### 5.3. Recipient Resolution & Permission Checks
1. Quy tắc lọc người nhận (Recipient Resolution):
   - Self-exclusion: Luôn loại trừ `recipient_id == actor_id` (áp dụng thống nhất kể cả `report_update` khi admin tự duyệt).
   - Trạng thái tài khoản: Chỉ gửi community/moderation notification in-app khi người nhận có `status == 'active'` (sửa lỗ hổng của `notify_followers` hiện tại). Riêng `moderation.account_banned` gửi qua Email dù `status == 'banned'`.
   - Chống trùng đa vai trò (Single-Action Consolidation):
     - Trong `create_comment()`: nếu `post.user_id == parent_comment.user_id`, chỉ gửi 1 event `comment.replied` (ưu tiên cao hơn `comment.created`).
     - Trong `share_post()`: khi `shared_post.status == 'active'`, loại trừ `post.user_id` khỏi danh sách `notify_followers` của người share nếu đã gửi `post.shared`.
   - Fan-out an toàn: Với tác giả có nhiều follower (`notify_followers`), nếu vượt ngưỡng (ví dụ > 100 followers), chỉ enqueue 1 batch job vào `outbox_events` thay vì insert hàng nghìn row `notifications` đồng bộ trong HTTP request.
2. Kiểm tra quyền (Permission Checks):
   - Tại thời điểm phát sinh (Producer): Chỉ phát notification tương tác (`like`, `comment`, `reply`, `share`) khi tài nguyên đích ở trạng thái `active`. Không gửi `post_share` khi bài share còn `pending`.
   - Tại thời điểm gửi (Worker/Dispatcher): Trước khi gửi Email hoặc đẩy Realtime, kiểm tra nhanh tài nguyên đích chưa bị `deleted`/`rejected` (trừ thông báo moderation dành cho chính tác giả).
   - Tại thời điểm đọc (REST / WS): `GET/POST/DELETE /users/me/notifications*` luôn lọc `Notification.user_id == current_user.id` và yêu cầu `require_active_verified_user` ([`notifications/router.py`](../backend/app/modules/notifications/router.py)).

### 5.4. Persistence, Read/Unread/Delete, Deduplication, Retry & Recovery
- Tách bạch In-App Persistence vs Email Delivery:
  - Bảng `notifications` lưu lịch sử In-App cho người dùng đọc trên chuông thông báo.
  - Email (qua Resend) là kênh gửi ngoài hệ thống — không bao giờ thay thế bản ghi In-App đối với community/moderation notifications, và ngược lại lỗi tạm thời của Resend không được rollback bản ghi `notifications` hay nghiệp vụ gốc (đã được đảm bảo nhờ Outbox pattern).
- Read / Unread / Delete Lifecycle:
  - Hiện tại: `GET /users/me/notifications?unread_only=bool`, `POST .../read` (1 item), `DELETE .../{id}` (chỉ cho xóa khi `is_read == True`).
  - Thiết kế bổ sung (Planned):
    - Lưu `read_at: datetime | None` bên cạnh `is_read` để đồng bộ đa thiết bị và audit.
    - Bổ sung pagination (`cursor`/`limit`) + index `(user_id, is_read, created_at DESC, id DESC)`.
    - Bổ sung `GET /users/me/notifications/unread-count` và `POST /users/me/notifications/read-all`.
    - Cho phép `title`/`message` lưu Unicode (`Unicode` / `UnicodeText` trong SQLAlchemy & `nvarchar` trong SQL Server ở migration tương lai).
- Deduplication Strategy (2 tầng):
  1. Tầng In-App / Producer: Thêm `dedup_key` (nullable/indexed) hoặc kiểm tra trong window cho các hành động toggle (`post.liked`, `user.followed`, `moderation.post_pending_admin`). Nếu cùng `dedup_key` tồn tại chưa đọc trong cửa sổ 24h, cập nhật `created_at` (hoặc bỏ qua tạo mới) thay vì spam dòng mới.
  2. Tầng Delivery / Outbox: Dùng `OutboxEvent.id` làm `Idempotency-Key` gửi lên Resend (Resend giữ 24h) và dùng `event_id` làm khóa khử trùng phía Frontend WebSocket store.
- Retry & Missed-Event Recovery:
  - Giữ nguyên cơ chế lease 5 phút, tối đa 8 lần retry theo hàm mũ (`min(30 * 2^attempts, 3600)` giây) của `OutboxRepository` ([`db/outbox.py`](../backend/app/db/outbox.py#L45-L80)).
  - Missed-Event Recovery (khi rớt mạng / worker down / client reconnect): Client dùng mốc `last_seen_id` hoặc `last_seen_at` gọi `GET /users/me/notifications?after_id={last_seen_id}` để lấy bù toàn bộ notification đã được lưu bền vững trong DB mà WS có thể đã bỏ lỡ.

## 6. Thiết kế Notification Preferences (Phối hợp `ST-02`)

### 6.1. Mô hình Preference & Default Behavior
Đề xuất bảng/cấu trúc `user_notification_preferences` (thuộc scope `ST-02` phối hợp với `NT-01`):
- Cấu trúc logic: `(user_id, event_key, in_app_enabled, realtime_enabled, email_enabled, updated_at)` + global toggle (`email_digest_mode` hoặc `mute_all_community_email`).
- Nếu user chưa có record preference (Default Behavior): Hệ thống fallback về `default_channels` trong Notification Type Registry (bảng bên dưới).

| Category / Event | `in_app` Default | `realtime` Default | `email` Default | User được phép tắt? |
|---|---|---|---|---|
| `auth.email_verification`, `auth.password_reset`, `auth.password_changed` | N/A (chỉ `password_changed` có In-App) | N/A | ON | KHÔNG (Non-disableable) |
| `auth.new_device_login` | ON | ON | ON | KHÔNG (Email bảo mật bắt buộc) |
| `moderation.account_banned`, `moderation.account_unbanned` | ON | ON (unban) | ON | KHÔNG (Thông báo trạng thái tài khoản bắt buộc) |
| `moderation.post_approved`, `post_rejected`, `post_removed_or_hidden`, `comment_hidden` | ON | ON | ON | In-App: KHÔNG; Email: CÓ (trừ policy bắt buộc nếu team chọn khóa) |
| `comment.created`, `comment.replied`, `comment.mentioned` | ON | ON | ON (hoặc Digest) | CÓ (theo từng kênh) |
| `post.liked`, `post.shared`, `post.new_from_following`, `user.followed` | ON | ON | OFF | CÓ (theo từng kênh) |
| `moderation.report_reviewed` | ON | ON | OFF | CÓ (theo từng kênh) |
| `moderation.post_pending_admin`, `content_reported_admin` (chỉ Admin) | ON | ON | OFF | CÓ (theo từng kênh) |

### 6.2. Thứ tự đánh giá Preference (Preference Evaluation Pipeline)
```text
1. Kiểm tra Event có thuộc nhóm Locked/Essential? -> Nếu có: ép bật kênh bắt buộc, bỏ qua opt-out.
2. Kiểm tra User status == 'active' & is_verified? -> Nếu banned/deleted: chặn mọi community notification; chỉ cho qua transactional account status email.
3. Kiểm tra User preference cho (user_id, event_key, channel) -> Nếu chưa thiết lập: dùng default của Registry.
4. Trả về danh sách kênh hợp lệ cho Worker dispatch (Email / Realtime).
```

## 7. Đánh giá Realtime Delivery (Current vs Planned)

Phạm vi: Chỉ thiết kế kiến trúc & event contract cho Notifications; không thiết kế Online Presence hay Direct Messaging.

### 7.1. So sánh Current vs Planned

| Khía cạnh | Current (Hiện tại trong repo) | Planned (Thiết kế mục tiêu) |
|---|---|---|
| Cơ chế giao tiếp | REST API cho lịch sử/read/delete và WebSocket cho event mới; post detail subscribe live comment/engagement/moderation. | REST/SQL Server là nguồn lịch sử; WebSocket là tín hiệu cập nhật UI, client fetch REST nếu cần nội dung đầy đủ. |
| Connection & Auth Handshake | `WS /ws/notifications` nhận `Sec-WebSocket-Protocol: uitconnect.notifications.v1, bearer, <access-token>`; xác thực access JWT, user active và profile đã hoàn thiện. Origin được đối chiếu với CORS allowlist. | JWT dài hạn không được gửi trong query string; nếu cần giảm việc chuyển token qua handshake headers, có thể bổ sung short-lived ticket sau này. Token hết hạn/user bị ban sẽ đóng socket. |
| Event Delivery Contract | Envelope v1 gồm `schema_version`, `event_id`, `event`, `sent_at`, `data`. User nhận notification lifecycle; người subscribe post nhận comment, engagement và moderation events. | Consumer deduplicate theo `event_id`; event không chứa dữ liệu ngoài quyền truy cập. |
| Heartbeat & Reconnect | Server gửi `server.ping`; client trả `{type: "pong"}`. Server đóng socket nếu heartbeat quá hạn. Frontend reconnect exponential backoff + jitter (tối đa 30s), resync REST sau khi mở lại. | Redis/WS delivery là best-effort; SQL Server record và REST fetch phục hồi notification state. |
| Multi-Instance Scaling | Redis Pub/Sub tùy chọn qua `REDIS_URL`; mỗi API instance subscribe và chỉ fan-out tới socket cục bộ. Nếu Redis không cấu hình/không sẵn, realtime chỉ hoạt động trong cùng API process. | Redis Pub/Sub không bền vững. Sự kiện bị lỡ được phục hồi từ SQL Server; cần outbox dispatch nếu yêu cầu bảo đảm publish eventual delivery độc lập với kết nối API. |

### 7.2. WebSocket Event Frame Contract (Implemented v1)

```json
{
  "schema_version": 1,
  "event_id": "outbox-uuid-or-notif-id",
  "event": "notification.created",
  "sent_at": "2026-12-15T14:30:01Z",
  "data": {
    "notification": {
      "id": 981,
      "user_id": "recipient-uuid",
      "actor_id": "actor-uuid",
      "type": "reply",
      "title": "New reply to your comment",
      "message": "minh replied to your comment.",
      "is_read": false,
      "post_id": 10,
      "comment_id": 452,
      "report_id": null,
      "created_at": "2026-12-15T14:30:00Z"
    }
  }
}
```
Các loại frame khác trong cùng contract: `notification.read` (đồng bộ trạng thái đọc giữa nhiều tab/thiết bị), `notification.read_all`, `server.pong`.

Live events (implemented): `comment.created`, `post.engagement.updated` (likes/comments/shares count) và `moderation.content.updated`. Comment event includes content/author needed to render for authorized post subscribers; it is sent only after commit. Post subscribers are authorized against the post at subscribe time. Moderation frames contain IDs/status only; the author also receives their user-targeted notification. Reconnect reloads notification state from REST, reloads the open post and its comments, and therefore recovers from missed transient Pub/Sub events. Đây là live UI update, không phải presence/DM.

## 8. Mapping tới API Contract Chính Thức

Toàn bộ API contract chính thức được duy trì tập trung tại [`docs/API_ENDPOINTS.md`](./API_ENDPOINTS.md) (không tạo spec cạnh tranh). Bảng đối chiếu nhanh:

| Endpoint | Trạng thái | Ghi chú tích hợp |
|---|---|---|
| `GET /users/me/notifications?unread_only&after_id&limit` | Current | Hỗ trợ incremental fetch sau reconnect; `limit` tối đa 100 |
| `GET /users/me/notifications/unread-count` | Current | Trả `{ "unread_count": int }` cho badge & resync |
| `POST /users/me/notifications/{notification_id}/read` | Current | Đánh dấu 1 thông báo đã đọc; phát event đồng bộ nhiều tab |
| `POST /users/me/notifications/read-all` | Current | Đánh dấu toàn bộ đã đọc |
| `DELETE /users/me/notifications/{notification_id}` | Current | Chỉ cho phép xóa thông báo đã đọc; phát event đồng bộ nhiều tab |
| `GET /users/me/notification-preferences` & `PUT /users/me/notification-preferences` | Planned (`ST-02`) | Đọc & cập nhật tùy chọn kênh/sự kiện |
| `WS /ws/notifications` | Current | JWT subprotocol handshake; notifications + post topic events; Redis Pub/Sub tùy chọn |

## 9. Checklist Phối Hợp & Review Liên Module

### 9.1. Thiện & Đăng — Email Template & Message Contract
Cần thống nhất trước khi implement mở rộng template HTML/Text:
- [ ] Danh sách `template_id` trong Notification Matrix (`tpl_auth_`, `tpl_mod_`, `tpl_comment_`, `tpl_post_`) và bộ biến `variables` bắt buộc cho từng template.
- [ ] Format hiển thị tiêu đề, CTA button với `FRONTEND_URL + deep_link`, ngôn ngữ (Việt/Anh) và footer giải thích lý do nhận email / link quản lý preferences (với email community) hoặc cảnh báo bảo mật (với transactional email).
- [ ] Quy chuẩn fallback nếu biến `actor_username` / `post_title` bị `null` hoặc quá dài.

### 9.2. Bình — Outbox, Transaction & API Boundaries
Cần review trước khi viết code migration / dispatcher:
- [ ] Mở rộng `OutboxEvent.event_type` từ `'email.send'` sang `'notification.dispatch'` trong `app/db/outbox.py` mà vẫn giữ backward compatibility với `'email.send'`.
- [ ] Cơ chế `UnitOfWork` guard cho `notifications/service.py` (tương tự `enqueue_email`) để cấm tạo notification ngoài transaction.
- [ ] Giới hạn fan-out `notify_followers` trong request transaction (đẩy batch fan-out sang Outbox worker khi số follower lớn).
- [ ] Kế hoạch migration schema (`notifications` thêm `dedup_key`, `read_at`, `deep_link`/index + chuyển `nvarchar` cho text tiếng Việt; bảng `user_notification_preferences` phối hợp `ST-02`).

### 9.3. Owner các Module (`Auth`, `Posts`, `Comments`, `Users`, `Moderation`, `ST-02`)
- [ ] Auth: Quyết định thời điểm bật lại `email_verification` trên `/auth/register` và bổ sung `auth.password_changed` + `auth.new_device_login`.
- [ ] Posts & Comments: Sửa lỗi double-notify (`comment` + `reply`), thêm check `status == 'active'`, xử lý `update_post` về `pending`, sửa `share_post` pending flow, và thêm dedup cho `post_like`.
- [ ] Users: Thêm dedup cho `follow` và check `target_user.status == 'active'`.
- [ ] Moderation: Bắt buộc gửi Email cho `account_banned`/`account_unbanned`; thống nhất có giữ `post_reported`/`comment_reported` trước khi admin duyệt hay không; chặn double-approve/reject.
- [ ] ST-02: Chốt schema `user_notification_preferences` và danh sách email locked ở Mục 6.
