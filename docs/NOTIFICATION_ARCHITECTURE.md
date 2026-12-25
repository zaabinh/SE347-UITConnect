# Notification Architecture — NT-01 / #8

## 1. Phạm vi và bằng chứng

Baseline `develop` tại `d4f433e` (25/12/2026). Tài liệu thiết kế, không thay đổi runtime hay migration. [PR #35](https://github.com/zaabinh/SE347-UITConnect/pull/35) giữ phạm vi NT-01; [PR #36](https://github.com/zaabinh/SE347-UITConnect/pull/36) là implementation cần review riêng. Các nhận xét về #36 dựa trên commit `baee50e`, viết trên develop cũ, trước API v1 và FE-01.

- [Notifications](../backend/app/modules/notifications/) có record SQL, helper tạo record, REST và UI [NotificationMenu](../frontend/features/notifications/NotificationMenu.tsx). Record gồm user, actor, type, title, message, tham chiếu post/comment/report, is_read và created_at.
- [Posts](../backend/app/modules/posts/application.py), [Comments](../backend/app/modules/comments/application.py), [Follow](../backend/app/modules/users/application.py), [Moderation/Admin](../backend/app/modules/moderation/application.py) tạo record trong use case. [Auth](../backend/app/modules/auth/application.py) enqueue email reset.
- [Outbox](../backend/app/db/outbox.py) và [worker](../backend/scripts/outbox_worker.py) hiện xử lý `email.send`; sender Resend hiện có được tái sử dụng. Không có dispatcher notification hoặc WebSocket trên develop.
- Các mục **implemented** chỉ xác nhận call site trên develop. **missing** là nhánh nghiệp vụ chưa có trigger; **proposed** là quyết định cần duyệt. Template, khóa dedup và deep link dưới đây là thiết kế đề xuất, trừ khi ghi rõ khác.

## 2. Notification Matrix

Quy ước kênh I là in-app, R là tín hiệu realtime từ record đã commit, E là email. Community mặc định I/R bật, E tắt. R chỉ có khi có kết nối; mất R vẫn đọc qua REST. Các khóa dedup là khóa logic đề xuất, chưa có unique constraint trên develop. Template là ID đề xuất để thống nhất với Thiện, không phải template đang gửi. Deep link dùng route frontend khi có thể, kiểm tra lại quyền tại thời điểm mở.

| Event / type hiện tại | Trạng thái và điều kiện | Recipient | Kênh / ưu tiên | Template | Preference | Dedup đề xuất | Deep link |
|---|---|---|---|---|---|---|---|
| auth.email_verification | missing, helper có; đăng ký đang verified và verify/resend tắt | email đăng ký | E / critical | auth_verify_v1 | bắt buộc | token issuance ID | /verify-email |
| auth.password_reset | implemented, forgot-password đủ điều kiện | chủ email | E / critical | auth_reset_v1 | bắt buộc | reset issuance ID | /reset-password |
| auth.password_changed | missing, reset thành công | chủ tài khoản | E; I đề xuất / critical | auth_changed_v1 | E bắt buộc | change event ID | /settings |
| auth.new_login | proposed, khi chính sách cảnh báo được duyệt | chủ tài khoản | E + I / high | auth_login_v1 | E thiết yếu theo policy được duyệt | alert event ID | /settings |
| user.followed / follow | implemented, tạo follow mới | người được follow | I/R, E tùy chọn / low | follow_v1 | community | follow transition ID; collapse theo actor/recipient | /profile/{actor_username} |
| post.liked / post_like | implemented, chuyển sang liked | tác giả khác actor | I/R, E tùy chọn / low | like_v1 | community | like transition ID; collapse theo post/actor/recipient | /post/{post_id} |
| comment.created / comment | implemented, tạo comment trên bài | tác giả bài khác actor | I/R, E tùy chọn / normal | comment_v1 | community | comment ID + recipient | /post/{post_id} |
| comment.replied / reply | implemented, có parent khác actor | tác giả parent | I/R, E tùy chọn / normal | reply_v1 | community | reply ID + recipient | /post/{post_id} |
| post.shared / post_share | implemented, share đang tạo cả khi pending | tác giả bài gốc khác actor | I/R, E tùy chọn / normal | share_v1 | community, chỉ khi share được công bố | shared post ID + recipient | /post/{shared_post_id} |
| post.published / new_post | implemented, admin tạo active, share active hoặc approve | follower của tác giả | I/R, E tùy chọn / low | following_post_v1 | community | publication transition ID + recipient | /post/{post_id} |
| post.submitted / post_pending | implemented khi tạo bài thường; missing khi sửa trở lại pending hoặc share pending | admin active trừ actor | I/R, E tắt / normal | pending_v1 | admin queue, I mặc định bật | submission ID + admin | /dashboard |
| post.approved / post_approved | implemented, pending → active | tác giả khác admin | I/R, E tùy chọn / high | approved_v1 | I mặc định bật, E tắt | transition ID + recipient | /post/{post_id} |
| post.rejected / post_rejected | implemented, pending → rejected | tác giả khác admin | I/R, E tùy chọn / high | rejected_v1 | I bắt buộc đề xuất, E tắt | transition ID + recipient | /post/{post_id} (tác giả vẫn xem được) |
| post.hidden / post_moderation | implemented, admin delete hoặc hide_post qua report | tác giả khác admin | I/R, E tùy chọn / high | post_hidden_v1 | I bắt buộc đề xuất | moderation action ID + recipient | /settings |
| comment.hidden / comment_moderation | implemented, hide_comment qua report | tác giả comment khác admin | I/R, E tùy chọn / high | comment_hidden_v1 | I bắt buộc đề xuất | moderation action ID + recipient | /settings |
| post.reported / post_report | implemented, report mới | admin active trừ reporter | I/R, E tắt / normal | post_report_v1 | admin queue | report ID + recipient | /dashboard |
| comment.reported / comment_report | implemented, report comment mới | admin active trừ reporter | I/R, E tắt / normal | comment_report_v1 | admin queue | report ID + recipient | /dashboard |
| post.reported_author / post_reported | implemented, báo tác giả ngay khi bị report | tác giả khác actor | I hiện tại; đề xuất bỏ / normal | legacy | không đề xuất | report ID + recipient | /post/{post_id} |
| comment.reported_author / comment_reported | implemented, báo tác giả ngay khi bị report | tác giả khác actor | I hiện tại; đề xuất bỏ / normal | legacy | không đề xuất | report ID + recipient | /post/{post_id} |
| report.reviewed / report_update | implemented, report chuyển khỏi pending | reporter | I/R, E tùy chọn / normal | report_update_v1 | moderation I bật, E tắt | report transition ID + recipient | /settings |
| account.banned / account_status | implemented I khi ban trực tiếp hoặc qua report; missing E | user bị ban | I + E / critical | account_banned_v1 | E bắt buộc | audit action ID + recipient | trang hỗ trợ công khai (chưa có) |
| account.restored / account_status | implemented I khi unban; missing E | user được mở khóa | I + E / high | account_restored_v1 | E bắt buộc | audit action ID + recipient | /feed |

Không có notification cho bookmark, view, unlike, unfollow, thay đổi tag hoặc đăng nhập thông thường. Email verification và reset là email giao dịch riêng, không tạo record in-app chứa liên kết có token. Email community mặc định tắt cho like/follow/comment/reply và các tương tác khác. Email moderation cho nội dung là tùy chọn, còn thông báo thay đổi trạng thái tài khoản là thiết yếu theo chính sách đề xuất cần chốt.

## 3. Kết quả đối chiếu và giới hạn

| Phát hiện | Bằng chứng và hướng xử lý |
|---|---|
| Đã xử lý trên develop | Posts và Comments dùng `require_visible`; các write liên quan khóa `post:{id}` trong UoW trên SQL Server. Visibility vẫn cho phép tác giả/admin xem bài chưa active, nên không đồng nghĩa mọi tương tác đều chỉ dành cho bài active. Moderation khóa post/report, kiểm tra pending và trả về khi cùng trạng thái; review report có xử lý lặp. Không còn kết luận approve/reject lặp vô điều kiện. |
| Trùng comment/reply | `create_comment` tạo cả hai khi tác giả bài cũng là tác giả parent. Ưu tiên reply cho cùng recipient; comment dùng post_id, reply đang trỏ parent thay vì reply mới. Flush lấy ID trước khi tạo record. |
| Share pending | `share_post` chỉ báo follower nếu active nhưng báo tác giả gốc ngay cả khi pending và không báo admin. Khi approve share, cần giải quyết thông báo tác giả gốc và loại trùng với follower. |
| Sửa bài | `apply_update` có thể chuyển về pending; `update_post` chưa báo admin khi có chuyển trạng thái. Chỉ phát một lần mỗi submission. |
| Recipient và trạng thái | Admin helper đã lọc active và bỏ actor; follower helper chưa lọc trạng thái user. Follow kiểm tra tồn tại và self nhưng chưa áp dụng điều kiện active cho target ở use case này. Các tương tác trên bài visible của owner/admin vẫn cần chính sách active riêng. |
| Report trước review | `report_post` và `report_comment` báo ngay tác giả, kèm report_id. Đề xuất chỉ báo admin khi tạo report, tác giả nhận quyết định sau review. |
| Toggle và transaction | Like/follow lặp cùng trạng thái đã có no-op và khóa; unlike rồi like lại vẫn tạo record mới. Helper tạo record không bắt buộc UoW; các call site nêu trên nằm trong UoW nghiệp vụ. Fan-out follower đồng bộ làm dài transaction. |
| Account ban | Record tồn tại nhưng user banned không dùng được REST thông thường. Cần email thiết yếu để nhận kết quả. |
| Email | Reset enqueue trong UoW; verification helper chưa được gọi từ luồng hoạt động. Reset token hết hạn sau 30 phút và token chưa dùng cũ bị xóa khi cấp mới. Worker chưa kiểm tra TTL token trước gửi. Không có email đổi mật khẩu hoặc cảnh báo đăng nhập. |
| Deep link | `NotificationMenu` hiện chỉ đánh dấu đã đọc, chưa điều hướng. Trang hồ sơ tra theo username, trong khi NotificationResponse chỉ có `actor_id`; cần bổ sung username qua API review hoặc resolver. `/settings` hiện chuyển hướng về `/profile/edit`, nên các dòng moderation và report trỏ tới đó chưa có trang đích phù hợp, cần chốt với Na. `post_share` đang lưu ID bài gốc, còn link đề xuất trỏ bài share. |

## 4. Kiến trúc

SQL Server là nguồn dữ liệu bền vững. CoreAPI giữ Notifications và WebSocket Hub. #36 có mã hub, envelope v1, Redis relay tùy chọn và client realtime trên nhánh review; các đường REST legacy trong nhánh đó cần đối chiếu API v1 trước tích hợp. Preferences, durable dispatch và community email chưa được xác nhận hoàn tất.

```mermaid
flowchart LR
  D[Domain use case] --> N[Notification policy and recipients]
  D --> T[SQL transaction]
  N --> T
  T --> B[(Business records + notifications)]
  T --> O[(Outbox email.send)]
  O --> W[Existing Outbox Worker]
  W --> E[Resend]
  B --> A[CoreAPI REST]
  B -. after commit best effort .-> H[CoreAPI WebSocket Hub]
  H -. optional relay .-> R[Redis Pub/Sub]
  H --> C[Browser]
  A --> C
```

Luồng community thông thường ghi business và record cùng transaction. Nếu rollback thì không có record hoặc tín hiệu. Nếu email được chọn, enqueue `email.send` cùng transaction theo contract hiện có; worker gọi provider ngoài transaction. Trường hợp email thiết yếu không cần record, enqueue cùng thay đổi nghiệp vụ. Sau commit mới phát tín hiệu realtime. Redis lỗi thì REST vẫn hoạt động, realtime có thể chỉ tới client cùng process.

```mermaid
sequenceDiagram
  participant D as Domain
  participant DB as SQL Server
  participant H as CoreAPI Hub
  participant A as CoreAPI REST
  participant W as Outbox Worker
  participant E as Resend
  participant C as Client
  D->>DB: Begin, business write + notification + optional email.send
  D->>DB: Commit
  D-->>H: Best-effort notification ID
  H-->>C: notification.created
  W->>DB: Claim email.send
  W->>E: Send outside transaction
  W->>DB: Record outcome
  C->>H: Reconnect
  C->>A: GET notifications on reconnect
  A->>DB: Read current records
  DB-->>A: Records
  A-->>C: REST response
```

Với fan-out lớn, cần quyết định riêng với Bình và Thiện. `notification.dispatch` bền vững và fan-out bất đồng bộ là mở rộng đề xuất, cần handler mới và migration nếu cần. Worker hiện chỉ nhận `email.send`; không enqueue loại mới vào worker hiện tại. Với phương án async, transaction gốc lưu durable event, consumer ghi từng batch idempotent và checkpoint; record của từng recipient commit cùng email event tương ứng. Không giữ transaction khi gọi provider.

## 5. Event contract và policy

Envelope nghiệp vụ đề xuất gồm `event_id` UUID ổn định, `event_type` (ví dụ `comment.replied`), `schema_version` số nguyên, `occurred_at` UTC, `actor_id` nullable, `subject` gồm kind/id, `correlation_id` và `data` tối thiểu gồm post/comment/report ID cần thiết. Không chứa token, nội dung riêng tư hoặc địa chỉ email. Thay đổi không tương thích tăng version; consumer từ chối version chưa hỗ trợ và đưa vào diện xử lý vận hành. Envelope realtime #36 riêng gồm schema_version, event_id, event, sent_at, data.

Registry đề xuất ánh xạ event sang type, template version, priority, recipient resolver, allowed channels, defaults, locked channels và deep-link builder. Không nhận recipient hoặc URL tùy ý từ client. Resolver lấy chủ thể từ dữ liệu nghiệp vụ, loại actor và user không hoạt động đối với community, kiểm tra visibility của bài gốc khi share, quyền admin cho queue, và gộp recipient theo một hành động. Email trạng thái tài khoản có ngoại lệ cho tài khoản bị ban. Khi đọc hoặc mở link, kiểm tra quyền hiện hành; không đưa nội dung bị hạn chế vào email hoặc tín hiệu.

Đề xuất unique `(event_id, recipient_id, notification_type)` cho record và khóa riêng `(notification_id, channel)` cho delivery nếu cần theo dõi từng kênh. Retry giữ nguyên event_id. Like/follow cần phân biệt retry với chuyển trạng thái mới; collapse trong cửa sổ được chốt riêng để chống spam, không dùng timestamp theo phút làm ID giao dịch. Chưa có các constraint này trên develop.

## 6. Persistence và phục hồi

Develop lưu is_read, chỉ owner được đọc/sửa; DELETE chỉ cho record đã đọc. PUT read lặp an toàn. Đề xuất bổ sung event ID/type version, unique constraint, chỉ mục user/created_at/id và phân trang cursor khi contract được duyệt. Read là trạng thái bền vững; xóa không cho retry tạo lại cùng event. Nếu xóa vật lý, giữ dấu dedup riêng trong thời hạn retry đã thống nhất. Retention và Unicode title/message cần xác nhận với owner DB trước migration.

Outbox hiện claim có lease 5 phút, retry backoff tối đa 1 giờ, dùng event ID làm idempotency key gửi email. Event chuyển sang failed khi một lần gửi báo lỗi ở attempt thứ 8 trở đi. Nếu worker dừng đột ngột rồi event được claim lại sau lease, giới hạn này chưa được áp dụng. Lỗi gửi chỉ lưu tên exception trong DB, worker chưa log kết quả. Hai khoảng trống này thuộc INF-01, xem [PROJECT_STATUS](development/PROJECT_STATUS.md). Provider acceptance chưa chứng minh inbox delivery. Worker không xác thực TTL token trước gửi; kiểm tra TTL và xử lý failed/replay là đề xuất riêng. Không ghi payload nhạy cảm vào log. Nếu worker dừng, event vẫn nằm trong DB; failed cần quy trình vận hành có kiểm soát. Realtime mất không làm mất record.

## 7. ST-02 Preferences

Đề xuất lưu theo user/type/channel với unique key; không có row thì dùng registry defaults. I/R mặc định bật cho community, email community tắt. Moderation quan trọng giữ I bật; email security/transactional thiết yếu luôn bật và không xuất hiện như toggle có thể tắt. Admin queue chỉ áp dụng cho admin. Quyết định với owner sản phẩm trước khi cho tắt I cho từng type.

Đánh giá policy khi tạo record và khi enqueue email, áp dụng opt-out mới nhất trước gửi nếu thiết kế delivery hỗ trợ. Với email thiết yếu bỏ qua community opt-out. R chỉ phát cho record đã lưu và được phép; tắt R không xóa record. Nếu tắt I cho một type tùy chọn, không phát notification.created cho type đó. Preference API và persistence chưa có trên develop; cần thống nhất semantics email-only trước triển khai.

## 8. Realtime và REST

Develop dùng REST và UI tải danh sách khi mở menu. #36 có WebSocket Hub theo process, handshake gắn user đã xác thực, subprotocol `uitconnect.notifications.v1`, heartbeat và optional Redis Pub/Sub; đây là implementation đang review. Connection phải kết thúc khi phiên không còn hợp lệ. Chỉ thiết kế notification delivery, không mở rộng presence hoặc direct messaging.

Client reconnect theo thiết kế có backoff và jitter, làm mới qua cơ chế phiên hiện có, rồi GET danh sách để đối chiếu theo notification ID. Khi reconnect, tab focus hoặc nghi mất event, tải lại REST; không dựa vào Pub/Sub để replay. Develop chưa có cursor hoặc unread-count riêng, nên resync hiện tải danh sách và đếm unread phía client. Khi mở rộng dữ liệu, thêm pagination và cursor theo API review. Duplicate signal được bỏ qua bằng ID. Redis Pub/Sub không lưu lịch sử; nhiều process cần relay để giảm mất tín hiệu giữa instance. Redis down không được làm CoreAPI hoặc REST dừng. Theo dõi lỗi relay và dùng polling có giới hạn khi cần.

Yêu cầu với Redis theo [kế hoạch hạ tầng](development/INFRA_DOCKER_REDIS_PLAN.md)

- Redis không chặn CoreAPI khởi động hoặc `/health`. Compose của `baee50e` để backend chờ Redis healthy, cần bỏ ràng buộc này và đưa Redis vào profile tùy chọn.
- Dùng shared client và cấu hình do Bình cung cấp, có timeout và đóng pool ở lifespan. `baee50e` tự tạo client và không thử kết nối lại nếu Redis lỗi lúc khởi động.
- Tên channel có tiền tố môi trường. `baee50e` dùng cố định `uitconnect:realtime:v1`. Logical DB không tách được Pub/Sub, nên mỗi consumer cần ACL user riêng khi dùng chung instance với quota và rate limit.
- CoreAPI ngoài VPS chỉ kết nối Redis qua TLS và ACL, không mở cổng plaintext ra Internet.

Trên nhánh review #36, [service](../backend/app/modules/notifications/service.py) của develop chưa có callback. Bản review dùng callback sau commit cho created và các thay đổi read/delete, đồng thời thêm read-all, unread-count và live topic. Đây là mã đang review, chưa phải API được duyệt. Phạm vi NT-01 chỉ đề xuất notification delivery; live post subscriptions của nhánh review cần đánh giá riêng. Khi kiểm thử tích hợp cần phân biệt tín hiệu bị mất và record đã commit, đồng thời kiểm tra reconnect giữa hai instance.

## 9. API mapping

Nguồn chính thức là [API_CONTRACT.md](API_CONTRACT.md), mục Notifications. Mapping trên develop

| Method và path | Thành công | Hành vi |
|---|---|---|
| GET /api/v1/notifications?unread_only=false | 200 | Danh sách của user |
| PUT /api/v1/notifications/{notification_id}/read | 200 | NotificationResponse |
| DELETE /api/v1/notifications/{notification_id} | 204 | Chỉ xóa record đã đọc |

Không tìm thấy hoặc không thuộc user trả 404; xóa chưa đọc trả 400. Read-all, unread-count, preferences và WebSocket không nằm trong REST contract develop hiện tại. #36 cần map lại các route legacy sang v1, xác nhận status và cập nhật contract sinh từ OpenAPI nếu bổ sung REST. Không khôi phục API_ENDPOINTS.md.

## 10. Deployment và bước review

Bình phụ trách Worker VPS và AI Service VPS. Theo audit ngày 24/12/2026, VPS chưa chạy container nào và cấu hình Redis ở đó mới là placeholder, nên chưa có worker gửi email hoặc relay realtime trên môi trường này. Notification/Hub nằm trong CoreAPI, không có notification microservice. Redis tùy chọn khi nhiều process/instance; outage chỉ giảm realtime. Outbox DB cần được giữ và worker tiếp tục sau phục hồi. Không thay sender hoặc worker trong PR tài liệu này.

Trước tích hợp, Bình review thiết kế và boundary async; Thiện chốt message/template contract, email thiết yếu, retry và TTL. #36 cần kiểm tra API v1, visibility, commit/rollback, reconnect và multi-instance. Migration preferences/dedup và notification.dispatch thuộc công việc triển khai riêng.
