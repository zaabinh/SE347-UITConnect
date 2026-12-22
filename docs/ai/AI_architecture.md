# AI Draft & Discussion: Architecture and API Proposal

> **Issue:** [#7 AI-01](https://github.com/zaabinh/SE347-UITConnect/issues/7) · **PR:** [#11](https://github.com/zaabinh/SE347-UITConnect/pull/11)
> **Trạng thái:** Proposed. Chưa có code cho Draft, Discussion hoặc Gemini. Cập nhật 22/12/2026 theo quyết định AI Service độc lập ngày 21/12/2026.
> **Phạm vi:** AI Draft (P0) và Discussion Assistant (P1). Embedding, semantic search và tag suggestion do Chiều phụ trách (#9, #25, PR #29).
> **Nguồn chuẩn:** Ranh giới hệ thống theo [ARCHITECTURE.md](../development/ARCHITECTURE.md). Public API theo [API_CONTRACT.md](../API_CONTRACT.md). DTO trong file này là **đề xuất để review**, không phải contract chính thức.

## 1. Quyết định đã chốt

| Chủ đề | Quyết định | Nguồn |
|---|---|---|
| Scope | AI Draft P0, Discussion Assistant P1 | Review PR #11 |
| Runtime | Một `ai-service/` FastAPI dùng chung, tách khỏi CoreAPI | Issue #7, 21/12 |
| Provider | Gemini API, giữ `ModelProvider` và `FakeProvider` | Review PR #11 |
| Quota | Redis. Bình lo hạ tầng và shared client, Duy lo `UsageLimiter`, `RedisUsageLimiter` và chính sách | Review PR #11 |
| Đồng thời | Async Gemini client, `asyncio.Semaphore`, có acquisition timeout và provider timeout | Review PR #11 |
| Context | Chỉ nội dung công khai, còn hiệu lực. Bài share phải kiểm tra bài gốc | Review PR #11 |
| Lỗi | `ProblemDetails` có trường `code` | API-01 |
| Deploy | Bình phụ trách. Duy và Chiều bàn giao bản chạy local | Issue #7 |

## 2. Kiến trúc

```mermaid
flowchart LR
    FE["Next.js"] -->|"API v1 + JWT"| CORE
    subgraph CORE["CoreAPI (modular monolith)"]
        R["ai.router"] --> A["ai.application"]
        A --> L["UsageLimiter"]
        A --> C["ai.context"]
        A --> G["AIServiceClient"]
    end
    C --> DB[("SQL Server")]
    L --> RD[("Redis")]
    G -->|"REST JSON + service token"| S
    subgraph S["ai-service"]
        E["Embeddings (Chiều)"]
        W["Draft, Discussion (Duy)"]
        W --> P["ModelProvider"]
    end
    P -->|"HTTPS"| GM["Gemini API"]
```

| CoreAPI | AI Service |
|---|---|
| Xác thực user, quyền xem bài, quota theo user | Xác thực service token, giới hạn đồng thời |
| Đọc DB, chọn và cắt context | Prompt template, gọi Gemini |
| Kiểm tra lại quyền và nguồn trích sau inference | Kiểm tra cấu trúc output |
| Public DTO, `ProblemDetails`, feature flag | Internal DTO, lỗi đã che thông tin nhạy cảm |

AI Service không truy cập DB, không import code CoreAPI, không nhận user JWT. Frontend không gọi AI Service. Gemini API key chỉ nằm ở AI Service.

### 2.1 Vị trí code đề xuất

```text
backend/app/modules/ai/
  router.py         HTTP, auth, DTO
  schemas.py        Public DTO
  application.py    Điều phối use case
  context.py        Lấy context công khai
  limits.py         UsageLimiter, FakeUsageLimiter, RedisUsageLimiter
backend/app/core/ai_client.py    AIServiceClient dùng chung với embedding
ai-service/
  generation.py     Router Draft, Discussion
  providers.py      ModelProvider, FakeProvider, GeminiProvider
  prompts/          draft.v1.md, discussion.v1.md
```

`AIServiceClient` phục vụ cả Duy và Chiều, nên chỉ có một bản. Người viết cần được hai bên thống nhất (mục 10).

### 2.2 Quy tắc phụ thuộc

- `ai` được dùng `auth.dependencies`, `core` và hàm đọc công khai do `posts`, `comments` cung cấp.
- `ai` không import repository hoặc ORM model của module khác.
- Không module nghiệp vụ nào import `ai`, nên không có phụ thuộc vòng.
- CoreAPI khởi động và `/health` hoạt động bình thường khi AI hoặc Redis không chạy.

## 3. Luồng dữ liệu

### 3.1 AI Draft

```mermaid
sequenceDiagram
    actor U as User
    participant C as CoreAPI
    participant R as Redis
    participant S as AI Service
    participant G as Gemini
    U->>C: POST /api/v1/ai/drafts
    C->>C: Xác thực, validate, kiểm tra AI_DRAFT_ENABLED
    C->>C: Đọc danh mục tag, giải phóng DB session
    C->>R: Trừ quota
    alt Hết quota
        C-->>U: 429 AI_QUOTA_EXCEEDED
    else Còn quota
        C->>S: POST /internal/v1/draft
        S->>S: Chờ slot trong thời hạn
        S->>G: Generate
        alt Thành công
            G-->>S: JSON
            S-->>C: Draft hợp lệ
            C->>C: Lọc tag theo danh mục
            C-->>U: 200
        else Timeout hoặc lỗi
            S-->>C: 429, 502, 503 hoặc 504
            C-->>U: 503 AI_UNAVAILABLE
        end
    end
```

API chỉ trả bản nháp, không tạo bài. User sửa rồi đăng qua `POST /api/v1/posts`. Bài của user thường vẫn có trạng thái `pending` và chờ admin duyệt.

### 3.2 Discussion Assistant

```mermaid
sequenceDiagram
    actor U as User
    participant C as CoreAPI
    participant D as SQL Server
    participant S as AI Service
    U->>C: POST /api/v1/ai/posts/123/discussion-summaries
    C->>D: Kiểm tra quyền xem, đọc post và comment active
    C->>C: Tạo snapshot, giải phóng DB session
    C->>C: Trừ quota
    C->>S: POST /internal/v1/discussion
    S-->>C: Tóm tắt và source id
    C->>C: Loại source id không có trong context
    C->>D: Kiểm tra lại post và comment được trích
    C-->>U: 200 kèm nguồn
```

### 3.3 Đặc tính chung

| Thuộc tính | Đề xuất |
|---|---|
| Kiểu xử lý | Sync, non-streaming |
| Chờ slot ở AI Service | Tối đa 2 giây, quá hạn trả 429 nội bộ |
| Gọi Gemini | Tối đa 15 giây, quá hạn thì hủy lời gọi |
| CoreAPI chờ AI Service | Tối đa 20 giây tổng |
| Retry | Không tự retry, để tránh tăng chi phí và thời gian chờ |
| Hủy | Frontend dùng `AbortController`. Phía server dừng muộn nhất khi hết timeout |
| Đồng thời ở CoreAPI | Tối đa 8 lời gọi generation mỗi process, quá thì trả 503 ngay |
| Cooldown | Sau 5 lỗi liên tiếp, trả 503 ngay trong 30 giây |

Hai lưu ý khi triển khai trên code hiện tại:

1. **DB session:** `get_current_user` đã query DB, nên session đang mở transaction trước khi vào use case. Phải copy dữ liệu cần dùng rồi `rollback()` hoặc `close()` session **trước** khi gọi AI.
2. **Threadpool:** Các endpoint CoreAPI là hàm `def`, mỗi lời gọi AI chiếm một thread tới 20 giây. Giới hạn 8 lời gọi giữ phần thread còn lại cho chức năng chính.

## 4. Đề xuất Public API

Cả hai endpoint yêu cầu Bearer JWT và quyền `active_user`. Request dùng `extra="forbid"`. Trả 200 vì không tạo tài nguyên lưu trữ.

### 4.1 `POST /api/v1/ai/drafts`

`operation_id`: `ai_generate_draft`

| Field | Kiểu | Ràng buộc |
|---|---|---|
| `topic` | string | Bắt buộc, 5–200 ký tự sau trim |
| `key_points` | string[] | Tối đa 8 ý, mỗi ý 1–300 ký tự. Mặc định `[]` |
| `tone` | enum | `neutral`, `friendly`, `academic`. Mặc định `neutral` |
| `language` | enum | `vi`, `en`. Mặc định `vi` |

```json
{
  "topic": "Kinh nghiệm học môn Công nghệ Web",
  "key_points": ["Làm đồ án sớm", "Học Git từ đầu"],
  "tone": "friendly",
  "language": "vi"
}
```

```json
{
  "title": "Vài kinh nghiệm khi học môn Công nghệ Web",
  "content": "...",
  "suggested_tags": [{"id": 12, "name": "web", "slug": "web"}],
  "prompt_version": "draft.v1"
}
```

`title` dài 5–255 ký tự để khớp `CreatePostRequest`. `content` tối đa 6000 ký tự. `suggested_tags` tối đa 5 và chỉ gồm tag đã tồn tại.

### 4.2 `POST /api/v1/ai/posts/{post_id}/discussion-summaries`

`operation_id`: `ai_summarize_discussion`. Body: `{"language": "vi"}`.

```json
{
  "summary": "...",
  "key_points": [
    {
      "text": "Nhiều bạn khuyên bắt đầu đồ án sớm.",
      "sources": [{"type": "comment", "id": 456}]
    }
  ],
  "coverage": {"comments_used": 40, "comments_total": 73},
  "prompt_version": "discussion.v1"
}
```

`coverage` cho người dùng biết tóm tắt dựa trên bao nhiêu comment. Ý không còn nguồn hợp lệ bị loại. Nếu không còn ý nào, trả 503 `AI_UNAVAILABLE`.

### 4.3 Mã lỗi

| HTTP | `code` | Khi nào |
|---|---|---|
| 401, 403 | `UNAUTHORIZED`, `FORBIDDEN` | Theo contract hiện có. Bài chưa duyệt trả 403 với người không có quyền |
| 404 | `NOT_FOUND` | Bài không tồn tại hoặc đã xóa |
| 409 | `AI_CONTEXT_NOT_PUBLIC` | Người gọi xem được nhưng bài chưa công khai, hoặc bài gốc của bài share không còn active |
| 409 | `AI_NO_DISCUSSION` | Bài chưa có comment active |
| 422 | `VALIDATION_ERROR` | Input sai |
| 422 | `AI_CONTENT_BLOCKED` | Provider từ chối nội dung |
| 429 | `AI_QUOTA_EXCEEDED` | Hết lượt của user, kèm `Retry-After` |
| 503 | `AI_UNAVAILABLE` | AI tắt, timeout, quá tải, hết ngân sách chung, Redis lỗi hoặc response không hợp lệ |

Cần Bình duyệt ở API-01:
- Contract hiện chưa khai báo status 503.
- `problem()` trong `core/exceptions.py` đổi `detail` của **mọi** lỗi từ 500 trở lên thành `Internal server error.` Frontend vì vậy phải dựa vào `code`, không dựa vào `detail`, để hiện thông báo AI tạm không khả dụng.

## 5. Đề xuất Internal API

Header: `Authorization: Bearer <service-token>`, `Content-Type: application/json`, `X-Request-ID`. Giới hạn body của hai route này: 64 KiB.

**`POST /internal/v1/draft`**

```json
{
  "topic": "...",
  "key_points": ["..."],
  "tone": "friendly",
  "language": "vi",
  "allowed_tags": ["web", "git"]
}
```

Trả `title`, `content`, `tags` (chỉ lấy từ `allowed_tags`), `prompt_version`, `model`, `usage`.

**`POST /internal/v1/discussion`**

```json
{
  "language": "vi",
  "items": [
    {"id": "post:123", "text": "..."},
    {"id": "comment:456", "text": "..."}
  ]
}
```

Trả `summary`, `key_points[].text`, `key_points[].source_ids`, `prompt_version`, `model`, `usage`.

`usage` gồm `input_tokens` và `output_tokens`. CoreAPI chỉ ghi metric, không trả ra public API.

| HTTP | `detail` | Ý nghĩa |
|---|---|---|
| 401, 413, 415 | Như embedding | Token, kích thước, content type |
| 422 | `invalid_request`, `content_blocked` | Input sai hoặc bị provider chặn |
| 429 | `busy` | Hết slot hoặc provider báo hết quota |
| 502 | `provider_error`, `invalid_output` | Gemini lỗi hoặc output sai cấu trúc |
| 503 | `generation_disabled` | Chưa cấu hình provider |
| 504 | `deadline_exceeded` | Quá thời hạn |

### 5.1 Thay đổi cần có trên nền PR #29

| Hiện tại | Cần thay đổi |
|---|---|
| Network `ai_private` có `internal: true` | Thêm network có outbound chỉ cho `ai-service`. Không publish cổng ra host |
| `admit()` kiểm tra token và model MiniLM cùng lúc | Tách xác thực token khỏi kiểm tra embedding |
| Timeout, slot, rate limit dùng chung | Cấu hình riêng cho generation |
| `/ready` chỉ có `embeddings` | Thêm `generation`. Không gọi Gemini khi probe |

## 6. Provider, prompt và cấu hình

```python
class ModelProvider(Protocol):
    async def generate(self, request: ModelRequest) -> ModelResult: ...
```

`ModelRequest` gồm system prompt, dữ liệu, JSON schema và giới hạn token. `ModelResult` gồm text, model và usage. `FakeProvider` trả kết quả cố định và mô phỏng được timeout, lỗi, output sai. Test tự động không gọi Gemini.

Prompt lưu thành file có version. Khi đổi prompt, tạo version mới và chạy lại bộ đánh giá ở mục 9.

| Nơi | Biến | Mặc định |
|---|---|---|
| CoreAPI | `AI_SERVICE_URL`, `AI_SERVICE_TOKEN` | Trống |
| CoreAPI | `AI_SERVICE_ENABLED`, `AI_DRAFT_ENABLED`, `AI_DISCUSSION_ENABLED` | `false` |
| CoreAPI | `AI_GENERATION_TIMEOUT_MS` | `20000` |
| CoreAPI | `AI_DRAFT_DAILY_LIMIT`, `AI_DISCUSSION_DAILY_LIMIT`, `AI_GLOBAL_DAILY_LIMIT` | `10`, `20`, `500` |
| AI Service | `GENERATION_PROVIDER` | `disabled` (hoặc `fake`, `gemini`) |
| AI Service | `GEMINI_API_KEY`, `GEMINI_MODEL` | Trống |
| AI Service | `GENERATION_TIMEOUT_MS`, `GENERATION_QUEUE_TIMEOUT_MS` | `15000`, `2000` |
| AI Service | `GENERATION_CONCURRENCY`, `GENERATION_MAX_OUTPUT_TOKENS` | `4`, `2048` |

Các con số là điểm khởi đầu, cần chỉnh theo số đo thực tế.

## 7. Quota và chi phí

- `UsageLimiter.consume(user_id, feature)` trừ lượt của user và lượt chung trong **một** thao tác atomic trên Redis.
- Cửa sổ tính theo ngày UTC, key có TTL.
- Không hoàn lượt khi AI Service đã nhận request, vì có thể đã phát sinh token.
- Redis lỗi thì endpoint AI trả 503. Chức năng khác không bị ảnh hưởng.
- `FakeUsageLimiter` dùng cho test và phát triển khi chưa có Redis. Không dùng ở staging hoặc production.

**Ước tính chi phí.** Giả định 1000 draft (700 token vào, 1000 token ra) và 500 tóm tắt (6000 vào, 800 ra) mỗi tháng. Token suy luận (thinking) tính vào token ra, nên số thật có thể cao hơn.

| Model | Giá mỗi 1 triệu token, vào / ra | Ước tính mỗi tháng |
|---|---|---|
| `gemini-3.5-flash-lite` | $0.30 / $2.50 | khoảng $4.6 |
| `gemini-3.8-flash`, giá từ 01/01/2027 | $1.50 / $7.50 | khoảng $16.1 |

Nguồn: [Gemini API pricing](https://aistudio.google.com/docs/pricing), đọc ngày 22/12/2026. Cần kiểm tra lại trước khi bật.

## 8. Bảo mật và quyền riêng tư

### 8.1 Dữ liệu được gửi tới Gemini

| Được gửi | Không gửi |
|---|---|
| Nội dung user nhập vào form AI Draft | Email, username, họ tên, avatar, profile |
| Tên tag công khai | JWT, service token, mật khẩu |
| Title và content của bài `active` | Bài `pending`, `rejected`, `hidden`, `deleted` |
| Content của comment `active` thuộc bài đó | Report, dữ liệu moderation, lịch sử xem, bookmark |

Nội dung bài và comment có thể tự chứa thông tin cá nhân do người viết gõ vào. Bản MVP không lọc được hết, nên UI cần ghi rõ nội dung sẽ được gửi tới Google Gemini.

### 8.2 Gói miễn phí của Gemini

Theo [điều khoản Gemini API](https://ai.google.dev/gemini-api/terms), với gói không trả phí Google dùng nội dung gửi lên và kết quả để cải thiện sản phẩm, người kiểm duyệt có thể đọc, và không được gửi thông tin nhạy cảm hoặc cá nhân. Gói trả phí không dùng dữ liệu cho mục đích đó.

**Đề xuất:** gói miễn phí chỉ dùng cho local với dữ liệu giả. Dữ liệu người dùng thật chỉ dùng gói trả phí.

Điều khoản cũng không cho dùng API trong ứng dụng hướng tới hoặc có khả năng được người dưới 18 tuổi truy cập. Sinh viên năm nhất có thể chưa đủ 18, nên nhóm cần quyết định cách xử lý trước khi bật cho người dùng thật.

### 8.3 Threat model

| Rủi ro | Biện pháp |
|---|---|
| Lộ bài chưa công khai | Kiểm tra quyền trước khi lấy context và trước khi trả kết quả |
| Bài share chứa nội dung bài gốc đã bị ẩn | Yêu cầu cả bài share và bài gốc đều `active` |
| Prompt injection trong bài hoặc comment | Tách dữ liệu khỏi chỉ thị, output theo schema, model không có tool và không có quyền ghi |
| Nguồn trích bịa | CoreAPI chỉ nhận id có trong context đã gửi |
| Lạm dụng chi phí | Quota user, quota chung, giới hạn input và output, feature flag |
| Lộ secret | Key chỉ ở AI Service, che lỗi provider, không ghi header hoặc prompt vào log |
| Output có HTML hoặc script | Frontend hiển thị như nội dung không tin cậy, không render HTML thô |

Prompt injection không thể chặn hoàn toàn. Thiết kế này giới hạn hậu quả ở mức một bản tóm tắt sai, không làm thay đổi dữ liệu.

### 8.4 Chọn context và lưu trữ

- Discussion lấy tối đa 40 comment `active` mới nhất. Cắt post ở 4000 ký tự, mỗi comment ở 500 ký tự, tổng 12000 ký tự.
- Không lưu prompt, context hoặc output ở CoreAPI, AI Service và log.
- Metadata vận hành giữ 30 ngày (đề xuất, Bình chốt theo hạ tầng log).

## 9. Đánh giá và kiểm thử

### 9.1 Chỉ số

| Chỉ số | Mục tiêu đề xuất |
|---|---|
| Output đúng schema | ≥ 99% |
| Draft hữu ích, 2 người chấm thang 1–5 | Trung bình ≥ 4 |
| Ý trong tóm tắt được nguồn trích hỗ trợ | ≥ 90% |
| Nguồn trích trả về nằm ngoài context | 0 |
| Từ chối đúng khi context không công khai | 100% |
| Độ trễ p95 của Draft / Discussion | ≤ 10 giây / ≤ 12 giây |

Bộ đánh giá gồm 30 mẫu Draft và 20 thread tự viết, có tiếng Việt, tiếng Anh, thread dài, ý kiến trái chiều và prompt injection. Không dùng dữ liệu người dùng thật.

### 9.2 Metric và log

Mỗi lời gọi ghi `request_id`, `feature`, `status`, `prompt_version`, `model`, token vào, token ra và `latency_ms`. Không ghi nội dung hoặc service token. Theo dõi tỷ lệ lỗi, p50, p95, tổng token mỗi ngày và số nguồn bị loại.

### 9.3 Acceptance test

- [ ] AI bật với `FakeProvider`: hai endpoint trả đúng DTO.
- [ ] AI tắt, dừng, timeout, trả JSON sai: CoreAPI `/health` và tạo bài vẫn hoạt động, endpoint AI trả 503 `AI_UNAVAILABLE`.
- [ ] Hết quota trả 429. Hai request đồng thời không vượt quota.
- [ ] Redis lỗi chỉ ảnh hưởng endpoint AI.
- [ ] Bài `pending`, `rejected`, `hidden`, `deleted` và bài share có bài gốc bị ẩn: không gọi AI Service.
- [ ] Bài hoặc comment bị ẩn trong lúc chờ AI: không trả nội dung liên quan.
- [ ] Source id lạ bị loại.
- [ ] Không giữ DB connection trong lúc gọi AI.
- [ ] Draft hoạt động khi model embedding chưa sẵn sàng.
- [ ] Log không chứa prompt, output hoặc secret.

## 10. Câu hỏi cần chốt

| # | Câu hỏi | Người chốt | Đề xuất |
|---|---|---|---|
| 1 | Duyệt path, DTO, mã lỗi và status 503 ở mục 4 | Bình | Như mục 4 |
| 2 | Ai viết `AIServiceClient` | Duy, Chiều | Chiều viết lõi trong PR 3, Duy thêm Draft và Discussion |
| 3 | Bốn thay đổi trên nền PR #29 | Chiều, Bình | Gộp vào PR Gemini của Duy |
| 4 | Dùng gói Gemini trả phí, ngân sách mỗi tháng | Bình | Trả phí trước khi có dữ liệu thật |
| 5 | Người dùng dưới 18 tuổi | Cả nhóm | Chưa bật cho người dùng thật khi chưa có cách xử lý |
| 6 | Khi nào có Redis | Bình | Dùng `FakeUsageLimiter` cho tới khi có |

## 11. Thứ tự triển khai

1. **PR A, AI Service:** tách `admit()`, `ModelProvider`, `FakeProvider`, `/internal/v1/draft`.
2. **PR B, AI Service:** `GeminiProvider`, network outbound, chạy thử local.
3. **PR C, CoreAPI:** module `ai`, `UsageLimiter`, `POST /api/v1/ai/drafts`, cập nhật OpenAPI theo quy trình API-01.
4. **PR D:** Discussion Assistant ở cả hai phía.
5. **Bàn giao cho Bình:** README, `.env.example`, kết quả test và số đo.

Nút AI Draft trên frontend đã được gỡ ở FE-03. Chỉ thêm lại khi PR C hoạt động.