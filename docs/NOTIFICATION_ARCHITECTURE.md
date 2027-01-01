# Notification Architecture — NT-01 / #8

## 1. Phạm vi và bằng chứng

Baseline `develop` tại `d4f433e` (25/12/2026). Tài liệu thiết kế, không thay đổi runtime hay migration. [PR #35](https://github.com/zaabinh/SE347-UITConnect/pull/35) giữ phạm vi NT-01; [PR #36](https://github.com/zaabinh/SE347-UITConnect/pull/36) là implementation cần review riêng, đối chiếu tại `436af1b` trên cùng baseline.

- [Notifications](../backend/app/modules/notifications/) có record SQL, helper tạo record, REST và UI [NotificationMenu](../frontend/features/notifications/NotificationMenu.tsx). Record gồm user, actor, type, title, message, tham chiếu post/comment/report, is_read và created_at.
- [Posts](../backend/app/modules/posts/application.py), [Comments](../backend/app/modules/comments/application.py), [Follow](../backend/app/modules/users/application.py), [Moderation/Admin](../backend/app/modules/moderation/application.py) tạo record trong use case. [Auth](../backend/app/modules/auth/application.py) enqueue email reset.
- [Outbox](../backend/app/db/outbox.py) và [worker](../backend/scripts/outbox_worker.py) hiện xử lý `email.send`; sender Resend hiện có được tái sử dụng. Không có dispatcher notification hoặc WebSocket trên develop.
- Tài liệu phân ba mức. **develop** là code đã merge, **PR #36** là code đang review, **planned** là phần chưa có code.
- Trong matrix, **implemented** chỉ xác nhận call site trên develop, **missing** là nhánh nghiệp vụ chưa có trigger, **proposed** là quyết định cần duyệt. Thay đổi của #36 được ghi riêng. Template, khóa dedup và deep link dưới đây là thiết kế đề xuất, trừ khi ghi rõ khác.

| Hạng mục | develop | PR #36 | Planned |
|---|---|---|---|
| In-app record, REST list/read/delete | Có | Giữ nguyên | |
| Unread-count, read-all, phân trang | | Có | |
| WebSocket, resync, Redis relay tùy chọn | | Có | |
| Email reset password qua Outbox | Có | Không đổi | |
| HTML và plain text cho email xác minh, đặt lại mật khẩu (#44) | Có hàm render, chưa nối vào luồng gửi (#6) | | |
| Email khác | | | Có |
| Preferences in-app (ST-02, #45) | Có, chưa có giao diện | | Lựa chọn email |
| Unique constraint chống trùng, `notification.dispatch` | | | Có |

## 2. Notification Matrix

Quy ước kênh I là in-app, R là tín hiệu realtime từ record đã commit, E là email. Community mặc định I/R bật, E tắt. R chỉ có khi có kết nối; mất R vẫn đọc qua REST. Các khóa dedup là khóa logic đề xuất, chưa có unique constraint trên develop. Template là ID đề xuất để thống nhất với Thiện, không phải template đang gửi. Deep link của thông báo in-app theo `NotificationMenu` trong #36, dấu — là không điều hướng. Trên develop, menu chỉ đánh dấu đã đọc. Backend kiểm tra lại quyền khi mở.

| Event / type hiện tại | Trạng thái và điều kiện | Recipient | Kênh / ưu tiên | Template | Preference | Dedup đề xuất | Deep link |
|---|---|---|---|---|---|---|---|
| auth.email_verification | missing, helper có; đăng ký đang verified và verify/resend tắt | email đăng ký | E / critical | auth_verify_v1 | bắt buộc | token issuance ID | /verify-email |
| auth.password_reset | implemented, forgot-password đủ điều kiện | chủ email | E / critical | auth_reset_v1 | bắt buộc | reset issuance ID | /reset-password |
| auth.password_changed | missing, reset thành công | chủ tài khoản | E; I đề xuất / critical | auth_changed_v1 | E bắt buộc | change event ID | chưa có trang bảo mật tài khoản |
| auth.new_login | proposed, khi chính sách cảnh báo được duyệt | chủ tài khoản | E + I / high | auth_login_v1 | E thiết yếu theo policy được duyệt | alert event ID | chưa có trang bảo mật tài khoản |
| user.followed / follow | implemented, tạo follow mới | người được follow | I/R, E tùy chọn / low | follow_v1 | community | follow transition ID; collapse theo actor/recipient | —; đề xuất /profile/{username}, response hiện chỉ có actor_id |
| post.liked / post_like | implemented, chuyển sang liked | tác giả khác actor | I/R, E tùy chọn / low | like_v1 | community | like transition ID; collapse theo post/actor/recipient | /post/{post_id} |
| comment.created / comment | implemented, tạo comment trên bài; #36 bỏ qua khi tác giả bài đã nhận reply | tác giả bài khác actor | I/R, E tùy chọn / normal | comment_v1 | community | comment ID + recipient | /post/{post_id} |
| comment.replied / reply | implemented, có parent khác actor | tác giả parent | I/R, E tùy chọn / normal | reply_v1 | community | reply ID + recipient | /post/{post_id} |
| post.shared / post_share | implemented, develop báo cả khi share pending; #36 chỉ báo khi share active hoặc được duyệt | tác giả bài gốc khác actor | I/R, E tùy chọn / normal | share_v1 | community, chỉ khi share được công bố | shared post ID + recipient | /post/{shared_post_id} trong #36; develop lưu ID bài gốc |
| post.published / new_post | implemented, admin tạo active, share active hoặc approve; missing khi admin tự chuyển bài pending sang active; lặp khi duyệt lại | follower của tác giả; #36 chỉ lấy follower active và loại tác giả gốc của bài share | I/R, E tùy chọn / low | following_post_v1 | community | post ID + recipient, chỉ lần công bố đầu tiên | /post/{post_id} |
| post.submitted / post_pending | implemented khi tạo bài thường; missing trên develop khi sửa trở lại pending hoặc share pending, #36 đã bổ sung | admin active trừ actor | I/R, E tắt / normal | pending_v1 | admin queue, I mặc định bật | submission ID + admin | /dashboard |
| post.approved / post_approved | implemented I + E, pending → active | tác giả khác admin | I/R + E / high | approved_v1 | bắt buộc | submission ID + recipient | /post/{post_id} |
| post.rejected / post_rejected | implemented I + E, pending → rejected, kèm lý do bắt buộc | tác giả khác admin | I/R + E / high | rejected_v1 | bắt buộc | transition ID + recipient | /post/{post_id} (tác giả vẫn xem được) |
| post.hidden / post_moderation | implemented I + E, admin delete hoặc hide_post qua report; chỉ báo khi bài thực sự chuyển sang ẩn | tác giả khác admin | I/R + E / high | post_hidden_v1, post_removed_v1 khi admin xóa | bắt buộc | lần chuyển trạng thái sang ẩn + recipient | — |
| comment.hidden / comment_moderation | implemented I + E, hide_comment qua report; chỉ báo khi comment thực sự chuyển sang ẩn | tác giả comment khác admin | I/R + E / high | comment_hidden_v1 | bắt buộc | lần chuyển trạng thái sang ẩn + recipient | /post/{post_id} |
| post.reported / post_report | implemented, report mới | admin active trừ reporter | I/R, E tắt / normal | post_report_v1 | admin queue | report ID + recipient | /dashboard |
| comment.reported / comment_report | implemented, report comment mới | admin active trừ reporter | I/R, E tắt / normal | comment_report_v1 | admin queue | report ID + recipient | /dashboard |
| post.reported_author / post_reported | implemented, báo tác giả ngay khi bị report | tác giả khác actor | I hiện tại; đề xuất bỏ / normal | legacy | không đề xuất | report ID + recipient | /post/{post_id} |
| comment.reported_author / comment_reported | implemented, báo tác giả ngay khi bị report | tác giả khác actor | I hiện tại; đề xuất bỏ / normal | legacy | không đề xuất | report ID + recipient | /post/{post_id} |
| report.reviewed / report_update | implemented, report chuyển khỏi pending | reporter | I/R, E tùy chọn / normal | report_update_v1 | moderation I bật, E tắt | report transition ID + recipient | — |
| account.banned / account_status | implemented I + E khi ban trực tiếp hoặc qua report; E kèm lý do nếu ban trực tiếp và admin có nhập | user bị ban | I + E / critical | account_banned_v1 | E bắt buộc | audit action ID + recipient | — (user bị ban không dùng được app) |
| account.restored / account_status | implemented I + E khi unban | user được mở khóa | I + E / high | account_restored_v1 | E bắt buộc | audit action ID + recipient | —; email mở /feed |

Không có notification cho bookmark, view, unlike, unfollow, thay đổi tag hoặc đăng nhập thông thường. Email verification và reset là email giao dịch riêng, không tạo record in-app chứa liên kết có token. Email community mặc định tắt cho like/follow/comment/reply và các tương tác khác. Email về quyết định kiểm duyệt nội dung và trạng thái tài khoản luôn được gửi cho người bị ảnh hưởng, không có tùy chọn tắt (Bình chốt 2026-12-27). Người báo cáo chỉ nhận in-app. Nội dung email hiện là plain text trong `notifications/moderation_emails.py`, chuyển sang layout HTML chung khi #44 xong.

## 3. Kết quả đối chiếu và giới hạn

**Đã xử lý trên develop.** Posts và Comments dùng `require_visible`; các write liên quan khóa `post:{id}` trong UoW trên SQL Server. Visibility vẫn cho phép tác giả/admin xem bài chưa active, nên không đồng nghĩa mọi tương tác đều chỉ dành cho bài active. Moderation khóa post/report, kiểm tra pending và trả về khi cùng trạng thái; review report có xử lý lặp. Không còn kết luận approve/reject lặp vô điều kiện.

| Phát hiện trên develop | Trong PR #36 |
|---|---|
| Reply cho tác giả bài tạo cả `comment` và `reply` | Đã sửa, mỗi người nhận một thông báo cho mỗi comment, ưu tiên `reply` |
| `comment` thiếu `comment_id`, `reply` trỏ comment cha | Đã sửa, cả hai trỏ comment mới |
| Share pending báo tác giả gốc và không báo admin | Đã sửa, pending chỉ báo admin; tác giả gốc active được báo khi share được duyệt |
| Tác giả gốc vừa nhận `post_share` vừa nhận `new_post` nếu follow người share | Đã sửa, chỉ nhận `post_share` |
| Sửa bài về pending không báo admin | Đã sửa, báo khi trạng thái chuyển sang pending |
| Follower bị ban hoặc đã xóa vẫn nhận record | Đã sửa, chỉ lấy follower active |
| Menu không điều hướng, badge trống tới khi mở menu | Đã sửa, dùng unread-count và deep link |
| Sửa bài đã duyệt rồi duyệt lại khiến follower nhận `new_post` lần nữa | Còn, `post_share` cũng lặp khi duyệt lại bài share. Chỉ nên gửi ở lần công bố đầu; `post_approved` vẫn gửi cho mỗi lần duyệt |
| Nhiều report cùng ẩn một bài hoặc comment khiến tác giả nhận thông báo lặp | Đã sửa ngoài #36, chỉ báo khi trạng thái thực sự đổi |
| Admin tự chuyển bài pending của mình sang active không báo follower | Còn. Nên xử lý như lần công bố đầu |
| `report_post` và `report_comment` báo tác giả trước khi review | Còn, giữ như develop. Đề xuất chỉ báo sau khi có quyết định |
| Unlike rồi like lại, hoặc unfollow rồi follow lại, tạo record mới | Còn. Lặp cùng trạng thái đã là no-op |
| Fan-out follower đồng bộ làm dài transaction | Còn, thuộc phần mở rộng `notification.dispatch` |

Các giới hạn khác

- Follow kiểm tra tồn tại và self nhưng chưa yêu cầu target active.
- Helper tạo record không bắt buộc UoW, nhưng mọi call site nêu trên đều nằm trong UoW nghiệp vụ.
- User bị ban có record nhưng không dùng được REST, nên email là kênh duy nhất họ đọc được.
- Email reset enqueue trong UoW, token hết hạn sau 30 phút và token chưa dùng cũ bị xóa khi cấp mới. Verification helper chưa được gọi từ luồng hoạt động. Chưa có email đổi mật khẩu hoặc cảnh báo đăng nhập.

## 4. Kiến trúc

SQL Server là nguồn dữ liệu bền vững. CoreAPI giữ Notifications và WebSocket Hub. Hub, Redis relay và client realtime nằm trong #36. Durable dispatch và community email là planned.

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

Luồng community thông thường ghi business và record cùng transaction. Nếu rollback thì không có record hoặc tín hiệu. Nếu email được chọn, enqueue `email.send` cùng transaction theo contract hiện có; worker gọi provider ngoài transaction. Trường hợp email thiết yếu không cần record, enqueue cùng thay đổi nghiệp vụ. Sau commit mới phát tín hiệu realtime. #36 làm việc này bằng `UnitOfWork.after_commit`; rollback thì không phát, callback lỗi chỉ được log và không đổi response. Redis lỗi thì REST vẫn hoạt động, realtime có thể chỉ tới client cùng process.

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
  H-->>C: notification.created (chỉ có ID)
  C->>A: GET unread-count, GET list nếu menu mở
  W->>DB: Claim email.send
  W->>E: Send outside transaction
  W->>DB: Record outcome
  C->>H: Reconnect
  C->>H: auth
  H-->>C: ready
  C->>A: GET unread-count, GET list nếu menu mở
  A->>DB: Read current records
  DB-->>A: Records
  A-->>C: REST response
```

`notification.dispatch` bền vững và fan-out bất đồng bộ là mở rộng đề xuất, cần handler mới và migration nếu cần. Worker hiện chỉ nhận `email.send`; không enqueue loại mới vào worker hiện tại. Với phương án async, transaction gốc lưu durable event, consumer ghi từng batch idempotent và checkpoint; record của từng recipient commit cùng email event tương ứng. Không giữ transaction khi gọi provider.

## 5. Event contract và policy

### 5.1 Tín hiệu realtime (PR #36)

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `v` | int | Version, hiện là 1. Client bỏ qua version khác. Thêm field không tăng version |
| `id` | UUID | ID của tín hiệu, không phải ID nghiệp vụ hoặc khóa chống trùng |
| `type` | string | Loại sự kiện |
| `topic` | string hoặc null | Null với sự kiện theo user |
| `sent_at` | datetime UTC | Thời điểm phát |
| `data` | object | Chỉ có ID, trạng thái và bộ đếm |

```json
{
  "v": 1,
  "id": "7d0c2f5e-3b7a-4c1e-9a55-0f6f3f1f2a10",
  "type": "notification.created",
  "topic": null,
  "sent_at": "2026-12-25T07:00:00Z",
  "data": {"notification_id": 15, "notification_type": "reply"}
}
```

| Type | `data` | Phát khi |
|---|---|---|
| `notification.created` | `notification_id`, `notification_type` | Record mới đã commit |
| `notification.changed` | `change`: `read`, `read_all` hoặc `deleted` | Trạng thái record đã đổi, giúp các tab đồng bộ |

### 5.2 Event nghiệp vụ (planned)

Dùng cho chống trùng và `notification.dispatch`. Chưa có trong develop hoặc #36.

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `event_id` | UUID | Ổn định qua các lần retry |
| `event_type` | string | Ví dụ `comment.replied` |
| `schema_version` | int | Tăng khi có thay đổi không tương thích |
| `occurred_at` | datetime UTC | Thời điểm xảy ra |
| `actor_id` | string hoặc null | Null với sự kiện hệ thống |
| `subject` | object | `kind` và `id` |
| `correlation_id` | string | Nối với request gốc |
| `data` | object | Các ID cần thiết |

```json
{
  "event_id": "0b6f4a52-8f0d-4a53-bb0e-5a1f6a7c9d31",
  "event_type": "comment.replied",
  "schema_version": 1,
  "occurred_at": "2026-12-25T07:00:00Z",
  "actor_id": "5b1e8c1a-6d2f-4f0e-8a3b-2c9d7e4f1a22",
  "subject": {"kind": "comment", "id": 91},
  "correlation_id": "2f1d7c3e-91b4-4f7a-a1d0-6c3b8e5f7a90",
  "data": {"post_id": 42, "parent_comment_id": 77}
}
```

Cả hai loại không chứa token, nội dung riêng tư hoặc địa chỉ email. Consumer của event nghiệp vụ từ chối version chưa hỗ trợ và đưa vào diện xử lý vận hành.

### 5.3 Registry, quyền và chống trùng

Registry đề xuất ánh xạ event sang type, template version, priority, recipient resolver, allowed channels, defaults, locked channels và deep-link builder. Không nhận recipient hoặc URL tùy ý từ client. Resolver lấy chủ thể từ dữ liệu nghiệp vụ, loại actor và user không hoạt động đối với community, kiểm tra visibility của bài gốc khi share, quyền admin cho queue, và gộp recipient theo một hành động. Email trạng thái tài khoản có ngoại lệ cho tài khoản bị ban. Khi đọc hoặc mở link, kiểm tra quyền hiện hành; không đưa nội dung bị hạn chế vào email hoặc tín hiệu.

Đề xuất unique `(event_id, recipient_id, notification_type)` cho record và khóa riêng `(notification_id, channel)` cho delivery nếu cần theo dõi từng kênh. Retry giữ nguyên event_id. Like/follow cần phân biệt retry với chuyển trạng thái mới; collapse trong cửa sổ được chốt riêng để chống spam, không dùng timestamp theo phút làm ID giao dịch. Các constraint này chưa có trên develop hoặc #36.

## 6. Persistence và phục hồi

Develop lưu is_read, chỉ owner được đọc/sửa; DELETE chỉ cho record đã đọc. PUT read lặp an toàn. #36 bổ sung read-all, unread-count và phân trang theo ID giảm dần, không cần migration. Planned gồm event ID, type version và unique constraint. Read là trạng thái bền vững; xóa không cho retry tạo lại cùng event. Nếu xóa vật lý, giữ dấu dedup riêng trong thời hạn retry đã thống nhất. Title/message là Unicode từ revision `20261227_08`. Retention cần xác nhận với owner DB trước migration.

Outbox hiện claim có lease 5 phút, retry backoff tối đa 1 giờ, dùng event ID làm idempotency key gửi email. Event chuyển sang failed khi một lần gửi báo lỗi ở attempt thứ 8 trở đi. Nếu worker dừng đột ngột rồi event được claim lại sau lease, giới hạn này chưa được áp dụng. Lỗi gửi chỉ lưu tên exception trong DB, worker chưa log kết quả. Hai khoảng trống này thuộc INF-01, xem [PROJECT_STATUS](development/PROJECT_STATUS.md). Provider acceptance chưa chứng minh inbox delivery. Worker không xác thực TTL token trước gửi; kiểm tra TTL và xử lý failed/replay là đề xuất riêng. Không ghi payload nhạy cảm vào log. Nếu worker dừng, event vẫn nằm trong DB; failed cần quy trình vận hành có kiểm soát. Realtime mất không làm mất record.

## 7. ST-02 Preferences

Người dùng tự bật/tắt sáu loại in-app: `post_like`, `comment`, `reply`, `post_share`, `follow`, `new_post`. Tất cả mặc định bật. Các loại còn lại (kết quả kiểm duyệt, report, trạng thái tài khoản, hàng chờ admin) luôn được gửi và API từ chối tắt. Danh sách và mặc định nằm ở `OPTIONAL_TYPES` trong `notifications/domain.py`.

- Bảng `notification_preferences` (revision `20261229_09`) lưu theo user/type/channel, hiện chỉ có channel `in_app`. Không có row thì dùng mặc định trong code.
- `create_notification` kiểm tra lựa chọn. Loại bị tắt không tạo record, không phát `notification.created` và trả `None`. `notify_followers` loại người đã tắt ngay trong query lấy follower.
- Lựa chọn chỉ ảnh hưởng thông báo mới. Thông báo cũ giữ nguyên, bật lại không tạo bù. Hành động gốc và tín hiệu cập nhật trang như `comment.created` không đổi.
- Tắt `reply` không nhận `comment` thay thế; tác giả gốc tắt `post_share` không nhận `new_post` thay thế.
- Chưa có lựa chọn email vì chưa gửi email community; khi có thì mặc định tắt. Email xác minh, đặt lại mật khẩu và quyết định kiểm duyệt luôn được gửi, không đọc preferences.

## 8. Realtime và REST

Develop chỉ có REST, UI tải danh sách khi mở menu. Phần dưới mô tả #36. Mã đóng, giới hạn kết nối và các live topic của bài viết, moderation nằm trong `docs/NOTIFICATION_REALTIME_SPEC.md` của PR đó. Không mở rộng presence hoặc direct messaging.

### 8.1 Kết nối

| Bước | Hành vi trong #36 |
|---|---|
| Mở kết nối | `/api/v1/ws`, kiểm tra `Origin` theo `CORS_ALLOWED_ORIGINS` trước khi accept |
| Xác thực | Message đầu tiên là `{"type":"auth","token":"..."}`, trong 5 giây. Token không nằm trong URL hoặc log |
| Điều kiện | Access token hợp lệ, tài khoản active và đã hoàn thành hồ sơ, giống REST |
| Duy trì | Server gửi heartbeat sau 25 giây không có tín hiệu; client coi 60 giây im lặng là mất kết nối |
| Gia hạn | Server báo `auth.expiring` trước 60 giây; client gửi token mới của cùng user trên kết nối đang mở |
| Mất quyền | Đóng khi token hết hạn. Ban được kiểm tra lại ngay sau commit, ngoài ra mọi kết nối được kiểm tra mỗi 60 giây |
| Logout | Client tự đóng. Server chưa thu hồi riêng được access token đã phát, giống REST |

`REALTIME_ENABLED` mặc định là `false` trong cấu hình ứng dụng, Compose local đặt `true`. Khi tắt, UI vẫn dùng REST.

### 8.2 Reconnect và resync

- Client chờ ngẫu nhiên trong giới hạn tăng từ 1 tới 30 giây, chỉ đặt lại sau khi kết nối ổn định 30 giây.
- Token bị từ chối thì refresh một lần qua cơ chế phiên hiện có. Tài khoản không còn quyền hoặc realtime tắt thì dừng thử lại.
- Client đọc lại REST sau `ready`, khi nhận `resync` và khi quay lại tab. Menu đóng chỉ tải unread-count, menu mở tải thêm danh sách.
- Tín hiệu trong 500 ms được gộp thành một lần tải. Tín hiệu trùng chỉ gây thêm một lần đọc REST, không tạo thông báo trùng.
- Khi đổi tài khoản, client xóa dữ liệu cũ và bỏ các response của tài khoản trước.
- Badge được tải khi mở trang và danh sách được tải khi mở menu, nên thông báo vẫn đọc được khi không có WebSocket. #36 không có polling dự phòng.

### 8.3 Nhiều instance và Redis

- Mỗi process có một hub riêng. Tín hiệu luôn được phát local trước, sau đó mới chuyển qua Redis nếu có `REDIS_URL`.
- Publish chạy trong task nền với hàng đợi có giới hạn, không chặn request. Redis Pub/Sub không lưu lịch sử; khi relay phục hồi, client nhận `resync` để đọc lại REST.
- Redis kết nối lazy nên không ảnh hưởng startup, `/health` hoặc REST. Compose dùng chung service `redis` với cache và backend không chờ Redis.
- Channel là `uitconnect:{app_env}:realtime:v1`. Staging và production bắt buộc `rediss://`, trừ host nội bộ không có dấu chấm.

## 9. API mapping

Nguồn chính thức là [API_CONTRACT.md](API_CONTRACT.md), mục Notifications.

| Method và path | Thành công | Hành vi | Nguồn |
|---|---|---|---|
| GET /api/v1/notifications?unread_only=false | 200 | Danh sách của user | develop |
| GET /api/v1/notifications?limit=20&before_id=100 | 200 | Trang theo ID giảm dần, `limit` từ 1 tới 100 | PR #36 |
| GET /api/v1/notifications/unread-count | 200 | `unread_count` | PR #36 |
| GET /api/v1/notifications/preferences | 200 | Lựa chọn của sáu loại được tắt, đã gộp mặc định | #45 |
| PATCH /api/v1/notifications/preferences | 200 | Đổi các loại được gửi, trả toàn bộ lựa chọn; 422 thì không lưu gì | #45 |
| PUT /api/v1/notifications/read-all | 200 | `updated_count`, gọi lặp an toàn | PR #36 |
| PUT /api/v1/notifications/{notification_id}/read | 200 | NotificationResponse | develop |
| DELETE /api/v1/notifications/{notification_id} | 204 | Chỉ xóa record đã đọc | develop |

Không tìm thấy hoặc không thuộc user trả 404; xóa chưa đọc trả 400. Các dòng của #36 chỉ có trong contract chính thức sau khi PR đó được merge. Giao thức WebSocket không nằm trong OpenAPI.

## 10. Deployment và phạm vi

Notification và Hub nằm trong CoreAPI, không có notification microservice. Redis là tùy chọn khi chạy nhiều process/instance, outage chỉ giảm realtime. Bình phụ trách Worker VPS và AI Service VPS. Worker dừng thì event vẫn nằm trong Outbox DB và được xử lý sau khi phục hồi. Theo [audit ngày 24/12/2026](development/INFRA_DOCKER_REDIS_PLAN.md), VPS chưa chạy worker hoặc Redis.

Các phần sau cần thống nhất riêng và không được triển khai trong tài liệu này

- Nội dung và contract của email template, email thiết yếu, kiểm tra TTL.
- `notification.dispatch`, fan-out bất đồng bộ và thay đổi worker.
- Unique constraint chống trùng và migration tương ứng.
- Shared Redis client và ACL khi dùng chung hạ tầng.
