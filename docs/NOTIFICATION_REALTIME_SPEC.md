# Đặc tả triển khai: Realtime Notifications và Live Events

> Trạng thái: đã triển khai trên nhánh `feature/notification-architecture`, chờ review. Baseline: `develop` tại `d4f433e` (25/12/2026).
> Bối cảnh thiết kế và notification matrix: `NOTIFICATION_ARCHITECTURE.md` trên nhánh `docs/notification-architecture`. Khi hai tài liệu khác nhau về realtime, tài liệu này là đề xuất mới hơn.
> Xây lại từ `develop`. Không cherry-pick code của PR #36; chỉ dùng review của PR đó làm yêu cầu.

## 1. Mục tiêu và phạm vi

| Hạng mục được giao | Kết quả cần có |
|---|---|
| Kiến trúc & WebSocket | Event schema, JWT handshake, kết nối theo user, heartbeat/reconnect, phân quyền |
| Realtime Notifications | Đẩy tín hiệu like/comment/follow/duyệt bài; SQL Server là nguồn dữ liệu; đồng bộ lại sau khi mất kết nối |
| Live Events & Scaling | Live comments, engagement, admin moderation; Redis Pub/Sub khi có nhiều instance |

**Ngoài phạm vi:** email và template, preferences (ST-02), `notification.dispatch` hoặc thay đổi worker, presence, direct messaging, microservice mới, deploy production.

**Nguyên tắc**

1. SQL Server và REST là nguồn sự thật. WebSocket chỉ là tín hiệu best-effort; mất tín hiệu không làm mất dữ liệu.
2. Chỉ phát sau khi commit thành công. Rollback thì không phát.
3. WebSocket không bao giờ cho xem nhiều hơn REST.
4. WS client chậm hoặc Redis lỗi không được làm chậm hay làm lỗi request REST.
5. Hub nằm trong CoreAPI. Redis là tùy chọn, không cần cho một instance.

## 2. Hiện trạng đã kiểm tra trong code

| Phát hiện | Hệ quả |
|---|---|
| `UnitOfWork` (`backend/app/db/uow.py`) chưa có after-commit; `lock()` đã có | Bổ sung after-commit, giữ nguyên `lock()` |
| Use case chạy trong threadpool (`def`), hub chạy trên event loop | Chuyển sự kiện qua `loop.call_soon_threadsafe` |
| `get_db` giữ session đến khi request kết thúc | Không dùng `Depends(get_db)` cho WebSocket, vì mỗi kết nối sẽ giữ một DB session |
| Access token chỉ có `sub`, `email`, `role`, `type`, `exp`; không gắn với `auth_sessions` | Server không biết access token nào thuộc phiên vừa logout (xem 4.4) |
| `GET /notifications` trả toàn bộ record, chưa có phân trang hoặc unread-count | Cần bổ sung REST để resync có giới hạn |
| `ix_notifications_user_id` có sẵn và `id` là clustered PK | Phân trang theo `id` trong một user không cần migration |
| `NotificationMenu` chỉ tải khi mở menu | Badge luôn trống cho tới khi mở menu; cần sửa |
| `check_api_contract.py` so khớp chính xác danh sách endpoint với `tests/api_v1_contract.json` | REST mới phải cập nhật file này. Route WebSocket không nằm trong OpenAPI |
| `shared/` không được import `features/` (có test kiểm tra) | Client WebSocket đặt trong `shared/`, xử lý nghiệp vụ đặt trong từng feature |
| `notifications.title` và `message` là `nvarchar` từ revision `20261227_06` | Giữ đúng dấu tiếng Việt; dấu đã mất trong record cũ không khôi phục được |

## 3. Kiến trúc

```mermaid
flowchart LR
  U[Use case trong UnitOfWork] -->|commit| DB[(SQL Server)]
  U -->|after-commit| H[Realtime Hub trong CoreAPI]
  H --> Q[Hàng đợi riêng từng kết nối] --> C[Browser]
  H -.->|tùy chọn| R[(Redis Pub/Sub)]
  R -.-> H2[Hub ở instance khác]
  C -->|REST resync| API[CoreAPI REST] --> DB
```

| Thành phần | Vị trí | Trách nhiệm |
|---|---|---|
| After-commit | `app/db/uow.py` | `uow.after_commit(callback)`; chạy sau commit, bỏ khi rollback |
| Hub | `app/core/realtime.py` (mới) | Kết nối, topic, hàng đợi, relay. Không biết nghiệp vụ |
| Endpoint WS | `app/api/v1/realtime.py` (mới) | Handshake, kiểm tra quyền, giao thức |
| Phát sự kiện | `application.py` hoặc `service.py` của từng module | Đăng ký tín hiệu trong UoW hiện có |
| Client FE | `frontend/shared/realtime/client.ts` (mới) | Một kết nối mỗi tab, reconnect, subscribe |

**Yêu cầu after-commit**

- Lỗi trong callback được nuốt và chỉ log tên exception; response nghiệp vụ không đổi.
- Callback chỉ đưa sự kiện vào hàng đợi có giới hạn. Không gọi mạng, không truy vấn DB.
- Mọi ID cần dùng phải lấy trước commit, vì SQLAlchemy expire object sau commit và đọc lại sẽ mở transaction mới.

## 4. Giao thức WebSocket

### 4.1 Kết nối và xác thực

URL: `/api/v1/ws` (`wss://` ngoài local).

1. Server kiểm tra `Origin` theo `CORS_ALLOWED_ORIGINS`. Thiếu hoặc sai thì từ chối trước khi accept.
2. Client gửi message đầu tiên trong 5 giây: `{"type":"auth","token":"<access token>"}`.
3. Server áp dụng cùng điều kiện với `require_active_verified_user`: access token hợp lệ, user tồn tại, `active`, đã hoàn thành hồ sơ.
4. Thành công thì trả `ready`. Trước đó mọi message khác đều bị từ chối.

Token đi trong message đầu tiên thay vì query string hoặc header subprotocol, vì URL và header dễ bị proxy ghi log. Cách này cũng cho phép gửi token mới trên kết nối đang mở. Không log nội dung message.

### 4.2 Envelope từ server

```json
{
  "v": 1,
  "id": "uuid",
  "type": "comment.created",
  "topic": "post:42",
  "sent_at": "2026-12-25T07:00:00Z",
  "data": {"post_id": 42, "comment_id": 7}
}
```

- `topic` là `null` với sự kiện theo user hoặc hệ thống.
- Thêm field mới không tăng `v`. Client bỏ qua `type` không biết; thay đổi phá vỡ thì tăng `v`.
- `data` chỉ chứa ID, trạng thái và bộ đếm. Không chứa nội dung bài, bình luận, email hoặc token.

### 4.3 Message

| Chiều | `type` | `data` / field | Ghi chú |
|---|---|---|---|
| C→S | `auth` | `token` | Lần đầu, và khi có token mới. Token mới phải cùng `sub` |
| C→S | `subscribe`, `unsubscribe` | `topic` | Lặp lại vẫn an toàn |
| S→C | `ready` | `heartbeat_seconds` | Xác thực xong |
| S→C | `heartbeat` | rỗng | Mỗi 25 giây |
| S→C | `auth.expiring` | `expires_at` | 60 giây trước khi token hết hạn |
| S→C | `subscribed` | rỗng | Ack |
| S→C | `subscription.error` | `code`: `FORBIDDEN`, `NOT_FOUND`, `INVALID_TOPIC`, `LIMIT` | Kết nối vẫn mở |
| S→C | `subscription.revoked` | rỗng | Mất quyền với topic |
| S→C | `resync` | rỗng | Có thể đã mất tín hiệu; client đọc lại REST |

| Close code | Ý nghĩa | Client |
|---|---|---|
| 1001, 1012 | Server tắt hoặc khởi động lại | Reconnect có backoff |
| 1013 | Quá tải hoặc client chậm | Reconnect có backoff, rồi resync |
| 4400 | Sai giao thức | Dừng, không lặp |
| 4401 | Thiếu, sai hoặc hết hạn token | Refresh một lần rồi kết nối lại; thất bại thì dừng |
| 4403 | Tài khoản không còn quyền | Dừng |
| 4404 | Realtime đang tắt (`REALTIME_ENABLED=false`) | Dừng |
| 4408 | Không gửi `auth` kịp | Reconnect có backoff |
| 4429 | Quá giới hạn kết nối hoặc message | Reconnect với backoff tối đa |

### 4.4 Vòng đời quyền

- **Hết hạn token:** timer riêng theo `exp`, độc lập với việc client có gửi message hay không.
- **Trạng thái tài khoản:** task riêng kiểm tra lại user mỗi 60 giây. Ban và unban phát tín hiệu nội bộ sau commit để đóng kết nối ngay.
- **Logout:** client tự đóng socket. Do access token không gắn với phiên, server không thể thu hồi riêng một token đã logout; giới hạn là `exp` (mặc định 60 phút), giống REST hiện tại. Muốn thu hồi thật cần thêm claim phiên, thuộc phần Auth của Thiện.
- **DB:** mỗi lần kiểm tra mở session ngắn trong threadpool rồi đóng ngay.

### 4.5 Giới hạn mặc định

| Giới hạn | Giá trị |
|---|---|
| Kết nối mỗi user trên một process | 10 |
| Topic mỗi kết nối | 10 |
| Kích thước message vào | 8 KiB (`ws_max_size` trong `app/__main__.py`) |
| Message vào | 30 mỗi 10 giây |
| Hàng đợi gửi mỗi kết nối | 64; đầy thì đóng 1013 |

Đây là giá trị khởi điểm, chưa có benchmark. Server dùng ping/pong của Uvicorn để phát hiện kết nối chết; `heartbeat` là để phía browser tự phát hiện.

## 5. Topic, sự kiện và phân quyền

| Topic | Quyền subscribe | Sự kiện | Phát từ |
|---|---|---|---|
| (theo user, tự động) | Chính user đó | `notification.created` `{notification_id, notification_type}` | `create_notification` |
| (theo user, tự động) | Chính user đó | `notification.changed` `{change: read, read_all, deleted}` | Các thao tác read/delete |
| `post:{id}` | `require_visible`, giống REST | `comment.created`, `comment.updated`, `comment.removed` `{post_id, comment_id}` | Tạo, sửa, xóa comment; ẩn comment qua report. Like comment chưa phát tín hiệu |
| `post:{id}` | như trên | `post.engagement` `{post_id, likes_count, comments_count, shares_count}` | Like, unlike, comment, share |
| `post:{id}` | như trên | `post.updated` `{post_id}` | Sửa bài |
| `admin:moderation` | Role admin | `moderation.queue_changed` `{kind: post hoặc report, id}` | Submit, duyệt, từ chối, tạo và xử lý report |

**Thu hồi quyền theo bài**

- Khi trạng thái bài đổi (sửa về pending, từ chối, ẩn, xóa), hub nhận tín hiệu nội bộ sau commit và chạy lại `require_visible` cho từng subscriber. Người không còn quyền nhận `subscription.revoked`; tác giả và admin vẫn giữ quyền giống REST.
- Vòng kiểm tra 60 giây cũng kiểm tra lại topic, phòng khi mất tín hiệu nội bộ. Vì vậy khoảng trễ tối đa khoảng 60 giây, và trong khoảng đó chỉ có thể lộ ID và bộ đếm.
- Khi subscribe: đăng ký trước, kiểm tra quyền sau, rồi mới ack. Thứ tự này tránh lọt một lần đổi trạng thái xảy ra ở giữa.
- Lỗi `ApplicationError` từ `require_visible` được đổi thành `subscription.error`, không làm rơi kết nối.
- User mất role admin bị gỡ khỏi `admin:moderation` ở lần kiểm tra kế tiếp.

## 6. REST bổ sung

Ba operation hiện có giữ nguyên method, path, status và schema.

| Operation | Hành vi |
|---|---|
| `GET /api/v1/notifications` | Thêm query tùy chọn `limit` (1–100) và `before_id`. Không truyền thì như cũ. Có truyền thì sắp theo `id` giảm dần. Response vẫn là mảng |
| `GET /api/v1/notifications/unread-count` (`notifications_unread_count`) | 200, `{"unread_count": 3}` |
| `PUT /api/v1/notifications/read-all` (`notifications_mark_all_read`) | 200, `{"updated_count": 3}`. Gọi lặp vẫn an toàn |

Không có `after_id`: transaction có ID nhỏ có thể commit sau ID lớn, nên client dùng `after_id` có thể bỏ sót. Client đọc lại trang đầu và gộp theo ID.

Cập nhật cùng thay đổi: `tests/api_v1_contract.json`, `tests/api_routes.json`, `tests/frontend_api_inventory.json`, `docs/API_CONTRACT.md` (sinh bằng `render_api_contract.py`), candidate OpenAPI và Postman. **Không sửa `approved-v1.json`.** Giao thức WebSocket không có trong OpenAPI, nên tài liệu này là nơi mô tả nó.

## 7. Sửa trigger notification

Các lỗi này sẽ hiện rõ khi có realtime, nên sửa trước khi phát tín hiệu.

| # | Hiện tại | Yêu cầu |
|---|---|---|
| T1 | Reply cho tác giả bài tạo cả `comment` và `reply` | Mỗi người nhận một thông báo cho mỗi comment, ưu tiên `reply` |
| T2 | `comment` không có `comment_id`; `reply` trỏ comment cha | Cả hai trỏ comment mới; flush trước để có ID |
| T3 | Share đang pending vẫn báo tác giả gốc, không báo admin | Khi pending chỉ báo admin. Khi được duyệt mới báo tác giả gốc |
| T4 | `post_share` trỏ bài gốc | Trỏ bài share. Nếu tác giả gốc cũng follow người share thì chỉ nhận `post_share` |
| T5 | Sửa bài về pending không báo admin | Báo một lần khi chuyển từ trạng thái khác sang pending |
| T6 | Follower bị ban hoặc đã xóa vẫn nhận record | Chỉ tạo cho follower `active` |

Follow-up, không làm ở đây: like/unlike lặp tạo nhiều thông báo, fan-out follower đồng bộ trong transaction, unique constraint chống trùng.

## 8. Frontend

**Client dùng chung**

- Kết nối khi có listener đầu tiên; đóng sau 5 giây khi không còn listener, để chuyển trang không ngắt kết nối.
- Backoff từ 1 giây, gấp đôi tới 30 giây, có full jitter. Chỉ reset sau khi kết nối ổn định 30 giây.
- Không nhận gì trong 60 giây thì coi như mất kết nối. Sự kiện `online` hoặc quay lại tab thì thử lại ngay.
- `shared/api/axios.ts` phát sự kiện khi lưu hoặc xóa phiên; tab khác dùng `storage` event. **Không polling token.** Cùng user thì gửi lại `auth`; đổi user thì xóa state, đóng và kết nối lại.
- Dùng `refreshAccessToken()` hiện có, không tạo luồng refresh thứ hai.

**Resync**

- Thứ tự: `ready`, subscribe lại, rồi mới gọi REST.
- Chạy khi kết nối lại, khi nhận `resync` và khi quay lại tab.
- Mỗi lần resync gắn với user và số thế hệ; kết quả cũ hoặc của tài khoản trước bị bỏ. Lỗi thì thử lại có backoff.

**Từng màn hình**

| Màn hình | Yêu cầu |
|---|---|
| `NotificationMenu` | Badge lấy từ `unread-count` ngay khi mount. Gộp tín hiệu trong 500 ms. Menu đóng chỉ gọi `unread-count`; menu mở gọi thêm trang đầu 20 mục. Có tải thêm, đọc tất cả, và mở bài theo `post_id` |
| `CommentSection` | Subscribe `post:{id}`. Tải lại comment sau 1 giây cộng jitter, không làm mất nội dung đang soạn hoặc vị trí cuộn |
| `PostDetailView` | Cập nhật bộ đếm từ `post.engagement`. Khi bị revoke thì gọi lại REST và hiện đúng trạng thái |
| `DashboardPage` | Admin subscribe `admin:moderation`, tải lại trang hiện tại có debounce, không ghi đè khi đang thao tác |

Mọi text mới có cả tiếng Việt và tiếng Anh. Mất WebSocket không hiện lỗi chặn thao tác, vì REST vẫn dùng được. Feed không có live update trong phạm vi này.

## 9. Redis và cấu hình

| Biến | Mặc định | Ghi chú |
|---|---|---|
| `REALTIME_ENABLED` | `false` | Tắt thì endpoint đóng bằng 4404; FE vẫn dùng REST |
| `REDIS_URL` | rỗng | Rỗng là chỉ phát trong process. Kiểu secret, không log |

- Channel: `uitconnect:{app_env}:realtime:v1`. Message có ID của instance gửi để bỏ qua bản của chính mình.
- Instance gửi luôn phát local trước. Publish Redis chạy trong task nền với hàng đợi có giới hạn và timeout; đầy thì bỏ và đếm.
- Kết nối lazy. Redis down không ảnh hưởng startup, `/health` hoặc REST. Subscriber tự kết nối lại, sau đó phát `resync` cho client local.
- Staging và production bắt buộc `rediss://`, trừ host nội bộ không có dấu chấm (ví dụ Render private network). Quy tắc kiểm tra nằm ở `Settings.validate_redis_url`. Nên dùng ACL user riêng.
- Relay dùng chung `REDIS_URL` và `redis_key()` của `app/core/redis.py`, nhưng giữ client riêng vì Pub/Sub cần kết nối dài hạn, timeout dài hơn và health check. Hub tạo và đóng client này trong lifespan.
- Compose: dùng chung service `redis` với cache, backend **không** `depends_on` Redis.

Khi tắt server, hub đóng kết nối bằng 1001 trước khi giải phóng `ai_client` và engine.

## 10. Kiểm thử và Definition of Done

| Nhóm | Ca bắt buộc |
|---|---|
| Transaction | Commit phát đúng một lần; rollback và lỗi commit không phát; callback lỗi không đổi response |
| Handshake | Sai Origin; không gửi auth; token sai, hết hạn hoặc là refresh token; user banned hoặc chưa hoàn thành hồ sơ |
| Vòng đời | Token hết hạn khi client **liên tục gửi message**; ban khi đang kết nối; gửi token mới; token của user khác bị từ chối |
| Phân quyền | Subscribe bài không có quyền không làm rơi kết nối; bài chuyển pending, ẩn, xóa thì revoke; tác giả và admin giữ quyền; user thường không vào được topic admin |
| Độ bền | Client chậm bị đóng, client khác vẫn nhận; Redis down lúc khởi động và lúc chạy; REST không chờ Redis |
| Multi-instance | Hai hub qua Redis thật: nhận chéo, không trùng, có `resync` sau khi Redis phục hồi |
| REST | Quyền sở hữu read/delete/read-all; phân trang; request cũ không đổi kết quả |
| Trigger | T1–T6 |
| Frontend | Backoff, đổi tài khoản, bỏ kết quả cũ, resync lỗi rồi thử lại, gộp tín hiệu, đồng bộ hai tab |

- Test FE dùng `node --test` hiện có, không thêm framework.
- `TestClient` không chạy lớp giao thức thật của Uvicorn. Cần thêm một smoke test với Uvicorn thật trên bộ phiên bản đã pin (`uvicorn 0.35.0`, `websockets 17.4`), vì chưa kiểm chứng hai bản này chạy cùng nhau.
- Lock và thứ tự sự kiện cần kiểm tra trên SQL Server; test SQLite không chứng minh được.

**Hoàn thành khi:** toàn bộ test backend, contract check, lint, typecheck, contract test và build frontend đạt; SonarCloud Quality Gate đạt; không có secret trong log; có hướng dẫn cấu hình, topology và smoke checklist cho Bình. Mục nào chưa chạy phải ghi rõ.

## 11. Thứ tự triển khai

Cả bốn giai đoạn nằm trong PR #36 theo quyết định của Đăng; thứ tự dưới đây là thứ tự nên review.

| GĐ | Nội dung | Điều kiện qua |
|---|---|---|
| 1 | Sửa trigger T1–T6; REST phân trang, unread-count, read-all; badge và menu | Contract check đạt, không cần WebSocket |
| 2 | After-commit, hub, handshake, vòng đời quyền; thông báo realtime; client FE | Hai trình duyệt nhận tức thì; mất mạng rồi có lại thì đủ dữ liệu |
| 3 | Topic bài viết và admin, thu hồi quyền, live comments và engagement | Test revoke đạt |
| 4 | Redis relay, tài liệu bàn giao | Test hai instance đạt, REST chạy bình thường khi Redis down |

**Cần chốt**

| # | Câu hỏi | Đề xuất | Người chốt | Chặn |
|---|---|---|---|---|
| Q1 | Có tiếp tục báo tác giả ngay khi nội dung bị report không? | Bỏ, chỉ báo sau khi có quyết định | Đăng + Bình | Không; giữ như cũ nếu chưa chốt |
| Q2 | Thư viện `redis` và client dùng chung với quota, auth rate limit | Dùng `redis==6.4.0`, `REDIS_URL` và namespace chung từ #48; relay giữ client Pub/Sub riêng | Bình duyệt | Không |
| Q3 | Nhánh làm việc | Đã chốt: dùng nhánh của PR #36, `feature/notification-architecture` | Đăng | Không |
| Q4 | `title` và `message` là `varchar` | Đã làm: migration `20261227_06` sang `nvarchar` (#53) | Bình duyệt | Không |

**Bàn giao vận hành**

1. Một instance: đặt `REALTIME_ENABLED=true`, để trống `REDIS_URL`. Không có migration.
2. Nhiều instance hoặc nhiều process: thêm `REDIS_URL`. Compose local đã đặt sẵn. Staging và production bắt buộc `rediss://`, trừ host nội bộ; ACL user chỉ cần quyền publish/subscribe trên channel `uitconnect:{app_env}:realtime:v1` và `PING`.
3. Proxy phải cho phép WebSocket upgrade tới `/api/v1/ws` và idle timeout lớn hơn 25 giây. `CORS_ALLOWED_ORIGINS` phải có đúng origin của frontend.
4. Smoke test: mở hai trình duyệt với hai tài khoản; like, comment, follow và duyệt bài; ngắt mạng rồi nối lại; ban một tài khoản đang mở; dừng Redis và kiểm tra REST cùng `/health`.
5. Rollback: đặt `REALTIME_ENABLED=false` rồi khởi động lại. Frontend tiếp tục dùng REST.

## 12. Đối chiếu với review của Bình

| Yêu cầu | Mục |
|---|---|
| API v1, contract, WebSocket URL, không sửa baseline | 4.1, 6 |
| Cấu trúc frontend mới | 3, 8 |
| Giữ `lock()`, visibility guard, AI client lifecycle | 3, 5, 9 |
| Expiry và trạng thái tài khoản độc lập với message | 4.4 |
| Lỗi `require_visible` khi subscribe; thu hồi quyền | 5 |
| Ưu tiên ID, không log JWT | 4.1, 4.2 |
| Redis publish không chặn request | 3, 9 |
| Không tải lại toàn bộ, không polling auth, resync đúng tài khoản | 8 |
| Audit trigger | 7 |
| Không mở rộng worker | 1 |
| Test, SonarCloud, bàn giao | 10, 11 |
