# AI Draft & Discussion: Architecture and API Proposal

> **Issue:** [#7 AI-01](https://github.com/zaabinh/SE347-UITConnect/issues/7) · **PR:** [#11](https://github.com/zaabinh/SE347-UITConnect/pull/11)
> **Trạng thái:** AI Draft đã triển khai từ AI Service tới giao diện (PR #38, #40, #41, #42), mặc định tắt. Đã có `RedisUsageLimiter`. Discussion vẫn là Proposed. Cập nhật 28/12/2026.
> **Phạm vi:** AI Draft (P0) và Discussion Assistant (P1). Embedding, semantic search và tag suggestion do Chiều phụ trách (#9, #25, PR #29, #30, #32).
> **Nguồn chuẩn:** Ranh giới hệ thống theo [ARCHITECTURE.md](../development/ARCHITECTURE.md). Public API theo [API_CONTRACT.md](../API_CONTRACT.md). DTO của AI Draft trong file này đã vào contract, DTO của Discussion là **đề xuất để review**.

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
| Giai đoạn thử nghiệm | Gemini Free với dữ liệu giả. Chưa bật cho người dùng thật | Review PR #11 |
| Client | Chiều sở hữu `AIServiceClient`, Duy thêm method generation trên cùng client | Review PR #11 |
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
        W["Draft, Moderation, Discussion (Duy)"]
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

### 2.1 Vị trí code

```text
backend/app/modules/ai/
  router.py         HTTP, auth, DTO
  schemas.py        Public DTO
  application.py    Điều phối use case
  context.py        Lấy context công khai (chưa có, thuộc Discussion)
  limits.py         UsageLimiter, FakeUsageLimiter, RedisUsageLimiter
backend/app/core/ai_client.py    AIServiceClient dùng chung với embedding
ai-service/
  generation.py     Router Draft, Moderation
  providers.py      ModelProvider, FakeProvider, GeminiProvider
  prompts/          draft.v1.md, moderation.v1.md, discussion.v1.md (chưa có)
frontend/features/ai/            Khung "Soạn nháp với AI", nút "Nhờ AI xem trước" ở danh sách bài chờ duyệt
```

`AIServiceClient` có `embed()` (PR #32), `draft()` (PR #41) và `moderate()`. Generation dùng bộ đếm lỗi, cooldown, timeout và pool kết nối riêng, để Gemini lỗi không làm tắt semantic search và ngược lại. Timeout riêng vì `AI_TIMEOUT_MS` mặc định là 1000 ms cho embedding.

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
        S->>S: admit() kiểm tra token, readiness, slot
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
    C->>D: Kiểm tra lại toàn bộ snapshot đã gửi
    alt Snapshot còn nguyên
        C-->>U: 200 kèm nguồn
    else Có thay đổi
        C-->>U: 409 AI_CONTEXT_CHANGED
    end
```

**Kiểm tra lại snapshot.** Tóm tắt có thể chứa ý từ mọi mục đã gửi, không chỉ mục được trích. Vì vậy sau inference, CoreAPI kiểm tra lại **toàn bộ** snapshot: user còn được phép, post, bài gốc (nếu là bài share) và từng comment vẫn `active`, nội dung không đổi so với hash lúc gửi. Chỉ cần một mục không đạt, CoreAPI bỏ cả kết quả và trả 409 `AI_CONTEXT_CHANGED`. Comment mới xuất hiện trong lúc chờ không làm kết quả mất hiệu lực.

### 3.3 Moderation Support

```mermaid
sequenceDiagram
    actor A as Admin
    participant C as CoreAPI
    participant D as SQL Server
    participant S as AI Service
    A->>C: POST /api/v1/ai/posts/123/moderation-suggestions
    C->>C: Kiểm tra role admin, AI_MODERATION_ENABLED
    C->>D: Đọc bài, phải đang pending
    C->>C: Copy title, content, tag, giải phóng DB session
    C->>C: Trừ quota
    C->>S: POST /internal/v1/moderation
    S-->>C: summary, flags
    C->>D: Đọc lại bài
    alt Bài không đổi và còn pending
        C->>C: Bỏ đoạn trích không có trong bài
        C-->>A: 200, chỉ là gợi ý
    else Bài đã sửa, đã xử lý hoặc đã xóa
        C-->>A: 409 hoặc 404
    end
```

Admin duyệt hoặc từ chối bằng `PUT /api/v1/admin/posts/{post_id}/moderation` như trước. Module `moderation` không import `ai`, nên AI lỗi không ảnh hưởng việc duyệt bài.

### 3.4 Đặc tính chung

| Thuộc tính | Đề xuất |
|---|---|
| Kiểu xử lý | Sync, non-streaming |
| Slot ở AI Service | Dùng `runtime.generation.admit()` (PR #30). Hết slot thì trả 429 nội bộ ngay, không xếp hàng |
| Gọi Gemini | Tối đa 15 giây, quá hạn thì hủy lời gọi |
| CoreAPI chờ AI Service | Tối đa 20 giây tổng |
| Retry | Không tự retry, để tránh tăng chi phí và thời gian chờ |
| Hủy | Frontend dùng `AbortController`. Phía server dừng muộn nhất khi hết timeout |
| Đồng thời ở CoreAPI | Tối đa 8 lời gọi generation mỗi process, quá thì trả 503 ngay |
| Cooldown | Sau 5 lỗi liên tiếp, trả 503 ngay trong 30 giây |

Hai lưu ý khi triển khai trên code hiện tại:

1. **DB session:** `require_active_verified_user` đã query DB, nên session đang mở transaction trước khi vào use case. Phải copy dữ liệu cần dùng rồi kết thúc transaction **trước** khi gọi AI.
2. **Async client:** `AIServiceClient` dùng `httpx.AsyncClient`, nên endpoint AI là `async def`. Query SQLAlchemy đồng bộ phải chạy trong threadpool để không chặn event loop.

## 4. Đề xuất Public API

Draft và Discussion dùng dependency `require_active_verified_user` (nhãn `active_user` trong API Contract). Moderation Support dùng `require_role("admin")`. Request dùng `extra="forbid"`. Trả 200 vì không tạo tài nguyên lưu trữ.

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

`title` dài 5–255 ký tự để khớp `CreatePostRequest`. `content` tối đa 3000 ký tự. `suggested_tags` tối đa 5 và chỉ gồm tag đã tồn tại.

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

`summary` tối đa 1200 ký tự. Tối đa 5 `key_points`, mỗi ý tối đa 300 ký tự và 3 nguồn. `coverage` cho người dùng biết tóm tắt dựa trên bao nhiêu comment. Ý không còn nguồn hợp lệ bị loại. Nếu không còn ý nào, trả 503 `AI_UNAVAILABLE`.

### 4.3 `POST /api/v1/ai/posts/{post_id}/moderation-suggestions`

`operation_id`: `ai_suggest_post_moderation`. Body: `{"language": "vi"}`.

```json
{
  "summary": "Bài viết rao bán đề thi cuối kỳ.",
  "flags": [
    {
      "category": "other",
      "quote": "bán đề thi cuối kỳ",
      "explanation": "Có dấu hiệu mua bán đề thi."
    }
  ],
  "truncated": false,
  "prompt_version": "moderation.v1"
}
```

`summary` tối đa 1000 ký tự, tối đa 10 `flags`, `quote` và `explanation` tối đa 500 ký tự. Prompt yêu cầu ngắn hơn, vì Gemini có thể bỏ qua giới hạn độ dài trong schema. `quote` là `null` khi AI không trích hoặc trích đoạn không có trong bài. Response cố ý không có trường kết luận duyệt hay từ chối.

### 4.4 Mã lỗi

| HTTP | `code` | Khi nào |
|---|---|---|
| 401, 403 | `UNAUTHORIZED`, `FORBIDDEN` | Theo contract hiện có. Bài chưa duyệt trả 403 với người không có quyền |
| 404 | `NOT_FOUND` | Bài không tồn tại hoặc đã xóa |
| 409 | `AI_CONTEXT_NOT_PUBLIC` | Người gọi xem được nhưng bài chưa công khai, hoặc bài gốc của bài share không còn active |
| 409 | `AI_NO_DISCUSSION` | Bài chưa có comment active |
| 409 | `AI_CONTEXT_CHANGED` | Nội dung trong snapshot bị sửa, ẩn hoặc xóa trong lúc chờ AI. User có thể thử lại |
| 409 | `POST_ALREADY_MODERATED` | Moderation Support: bài không còn `pending` |
| 422 | `VALIDATION_ERROR` | Input sai |
| 422 | `AI_CONTENT_BLOCKED` | Provider từ chối nội dung |
| 429 | `AI_QUOTA_EXCEEDED` | Hết lượt của user, kèm `Retry-After` |
| 503 | `AI_UNAVAILABLE` | AI tắt, timeout, quá tải, hết ngân sách chung, Redis lỗi hoặc response không hợp lệ |

Bình đã duyệt đề xuất và HTTP 503 trong review PR #11. `AI_CONTEXT_CHANGED` được duyệt ở review PR #38. Khi triển khai Discussion cần cập nhật API Contract và OpenAPI cùng PR. Lưu ý:
- Contract của `POST /api/v1/ai/drafts` đã khai báo status 503 và header `Retry-After` (mục 22 của API Contract).
- `problem()` trong `core/exceptions.py` đổi `detail` của **mọi** lỗi từ 500 trở lên thành `Internal server error.` Frontend vì vậy phải dựa vào `code`, không dựa vào `detail`, để hiện thông báo AI tạm không khả dụng.

## 5. Đề xuất Internal API

Header: `Authorization: Bearer <service-token>`, `Content-Type: application/json`, `X-Request-ID`. Giới hạn body của mỗi route này: 64 KiB.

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

`allowed_tags` tối đa 100 tag, mỗi tag 1–100 ký tự. Khi danh mục có nhiều tag hơn, CoreAPI chọn trước 100 tag để gửi.

Trả `title`, `content`, `tags` (chỉ lấy từ `allowed_tags`), `prompt_version`, `model`, `usage`.

**`POST /internal/v1/moderation`**

```json
{
  "title": "...",
  "content": "...",
  "tags": ["web"],
  "language": "vi"
}
```

`content` tối đa 8000 ký tự, `tags` tối đa 20 tag. Trả `summary`, `flags[].category`, `flags[].quote`, `flags[].explanation`, `prompt_version`, `model`, `usage`. CoreAPI kiểm tra lại đoạn trích.

**`POST /internal/v1/discussion`** (chưa có)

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
| 429 | `busy` | Hết slot, vượt rate limit hoặc provider báo hết quota |
| 502 | `provider_error`, `invalid_output` | Gemini lỗi hoặc output sai cấu trúc |
| 503 | `not_ready` | Generation đang tắt hoặc provider chưa sẵn sàng |
| 504 | `deadline_exceeded` | Quá thời hạn |

### 5.1 Runtime dùng chung (đã merge ở PR #30)

| Thành phần | Hiện trạng trên `develop` |
|---|---|
| Outbound | Overlay `docker-compose.ai-egress.yml`, mặc định không dùng |
| Xác thực | `admit()` kiểm tra service token trước, không phụ thuộc MiniLM |
| Giới hạn | Generation có timeout, slot và rate limit riêng qua `AI_GENERATION_*` |

**Readiness của generation:**
- `ready = True` khi `AI_GENERATION_ENABLED=true` và provider đã khởi tạo với cấu hình hợp lệ.
- `ready = False` khi thiếu key, thiếu model hoặc service đang dừng.
- `/ready` không gọi Gemini, nên `ready` không bảo đảm key còn hiệu lực hoặc còn quota.
- CoreAPI đọc cờ `generation`, không dùng mã HTTP chung của `/ready`.
- Lỗi generation không làm embedding ngừng phục vụ, và ngược lại.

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
| CoreAPI | `AI_SERVICE_ENABLED`, `AI_DRAFT_ENABLED`, `AI_MODERATION_ENABLED`, `AI_DISCUSSION_ENABLED` (chưa có) | `false` |
| CoreAPI | `AI_GENERATION_TIMEOUT_MS` | `20000` |
| CoreAPI | `AI_DRAFT_DAILY_LIMIT`, `AI_MODERATION_DAILY_LIMIT`, `AI_GLOBAL_DAILY_LIMIT` | `5`, `20`, `50` |
| CoreAPI | `AI_DISCUSSION_DAILY_LIMIT` (chưa có) | `5` |
| AI Service | `AI_GENERATION_ENABLED` (đã có) | `false` |
| AI Service | `AI_GENERATION_TIMEOUT_MS` (đã có) | `15000` |
| AI Service | `AI_GENERATION_CONCURRENCY`, `AI_GENERATION_REQUESTS_PER_MINUTE` (đã có) | `3`, `20` |
| AI Service | `AI_GENERATION_PROVIDER` (đã có) | Trống (hoặc `fake`, `gemini`) |
| AI Service | `AI_GENERATION_MAX_OUTPUT_TOKENS` (đã có) | `2048` |
| AI Service | `GEMINI_API_KEY`, `GEMINI_MODEL` (đã có) | Trống. `.env.example` dùng `gemini-3.5-flash-lite` |

Timeout của AI Service phải nhỏ hơn 20 giây mà CoreAPI chờ, để request không tiếp tục chạy khi CoreAPI đã bỏ.

Các con số là điểm khởi đầu, cần chỉnh theo số đo thực tế.

## 7. Quota và chi phí

- `UsageLimiter.consume(user_id, feature)` trừ lượt của user và lượt chung trong **một** thao tác atomic trên Redis.
- Cửa sổ tính theo ngày UTC, key có TTL.
- `UsageLimiter.refund(charge)` hoàn cả hai lượt, cũng trong một thao tác atomic. `consume` trả về `charge` có ngày đã trừ, để lượt trừ trước 00:00 UTC không bị cộng sang ngày mới. Mỗi `charge` chỉ hoàn tối đa một lần.
- **Hoàn lượt** khi chắc chắn chưa tốn token: không kết nối được AI Service, AI Service trả 429 `busy`, 503 `not_ready`, hoặc từ chối request trước khi sinh nội dung (401, 413, 415, 422 `invalid_request`).
- **Không hoàn lượt** khi AI Service có thể đã phát sinh token: timeout hoặc mất kết nối sau khi đã gửi, 500, 502, 504, output không hợp lệ, `content_blocked`.
- Nếu hoàn lượt thất bại vì Redis lỗi, endpoint vẫn trả 503 và lượt đó coi như đã dùng.
- Redis lỗi thì endpoint AI trả 503. Chức năng khác không bị ảnh hưởng.
- `FakeUsageLimiter` đếm trong bộ nhớ, dùng cho test và phát triển. Staging và production dùng `RedisUsageLimiter`; thiếu `REDIS_URL` thì trả 503.
- Redis giữ quota phải đặt `maxmemory-policy noeviction`. Chính sách tự xóa key có thể xóa bộ đếm và cấp lại quota trong ngày. Khi Redis khởi động lại mà không lưu dữ liệu, bộ đếm trong ngày về 0.

**Giới hạn mỗi request.**

| | Draft | Moderation Support | Discussion |
|---|---|---|---|
| Input | Tối đa 1 `topic` và 8 `key_points` theo mục 4.1 | Title, 8000 ký tự đầu của content, 20 tag | Tối đa 12000 ký tự context |
| Token ra (gồm thinking) | 2048 | 2048 | 2048 |
| Output bị cắt vì hết token | Coi là `invalid_output`, không trả bản dở dang | Như Draft | Như Draft |

**Ngân sách thử nghiệm.** Gemini Free với dữ liệu giả, chi phí $0, tối đa 50 request mỗi ngày cho toàn hệ thống. Nếu sau này chuyển sang gói trả phí với cùng giới hạn, giả định mỗi request dùng 6000 token vào và đủ 2048 token ra, `gemini-3.5-flash-lite` tốn tối đa khoảng $0.35 mỗi ngày. Tăng quota cần Bình duyệt.

**Ước tính chi phí khi dùng thật.** Giả định 1000 draft (700 token vào, 1000 token ra) và 500 tóm tắt (6000 vào, 800 ra) mỗi tháng. Token suy luận (thinking) tính vào token ra, nên số thật có thể cao hơn.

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
| Discussion: title và content của bài `active` | Discussion: bài `pending`, `rejected`, `hidden`, `deleted` |
| Discussion: content của comment `active` thuộc bài đó | Report, dữ liệu moderation, lịch sử xem, bookmark |
| Moderation Support: title, content, tag của một bài `pending` khi admin bấm nút | Tác giả, ảnh bìa, dòng ghi nguồn do hệ thống tạo ở bài share |

Nội dung bài và comment có thể tự chứa thông tin cá nhân do người viết gõ vào. Bản MVP không lọc được hết, nên UI cần ghi rõ nội dung sẽ được gửi tới Google Gemini.

Với Moderation Support, người bấm nút là admin nhưng nội dung là của tác giả. Trước khi bật cho người dùng thật, cần báo cho người đăng rằng bài chờ duyệt có thể được gửi tới Google Gemini.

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
| Nguồn trích bịa | CoreAPI chỉ nhận id có trong context đã gửi. Moderation Support chỉ giữ đoạn trích có trong bài |
| Admin tin AI thay vì đọc bài | Không có kết luận duyệt hay từ chối, UI nhắc tự đọc và có liên kết mở bài |
| Người đăng giấu nội dung trong dòng giống dòng ghi nguồn của bài share | CoreAPI chỉ bỏ dòng khớp đúng username hiện tại của tác giả gốc và id bài gốc, mọi dòng khác vẫn gửi. Nếu tác giả gốc đổi username sau khi bài được share, dòng ghi nguồn cũ (có username cũ) cũng được gửi |
| Người viết chèn câu lệnh để AI báo bài sạch | Prompt coi nội dung là dữ liệu, không có thao tác tự động nào dựa trên kết quả |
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
- [ ] Bất kỳ mục nào trong snapshot bị sửa, ẩn hoặc xóa trong lúc chờ AI, kể cả comment không được trích: trả 409 `AI_CONTEXT_CHANGED`, không trả tóm tắt.
- [ ] Source id lạ bị loại.
- [ ] Không giữ DB connection trong lúc gọi AI.
- [ ] Draft hoạt động khi model embedding chưa sẵn sàng.
- [ ] Generation lỗi liên tiếp không làm semantic search vào cooldown.
- [ ] Log không chứa prompt, output hoặc secret.

## 10. Trạng thái các quyết định

| # | Nội dung | Trạng thái |
|---|---|---|
| 1 | Path, DTO, HTTP 503 | Bình đã duyệt. Đã duyệt thêm `AI_CONTEXT_CHANGED` ở PR #38 |
| 2 | `AIServiceClient` | Chiều đã merge ở PR #32. Duy đã thêm `draft()` ở PR #41 |
| 3 | Bốn thay đổi trên AI Service | Chiều đã merge ở PR #30 |
| 4 | Gói Gemini | Free với dữ liệu giả trong giai đoạn thử nghiệm |
| 5 | Quyền riêng tư và người dùng dưới 18 tuổi | Chưa giải quyết. Chưa bật cho người dùng thật |
| 6 | Redis | Bình đã bàn giao client dùng chung ở PR #48. Đã có `RedisUsageLimiter`. Cần chốt việc mất số đếm khi Redis khởi động lại trước khi bật ở production |
| 7 | Hoàn lượt khi AI Service chưa xử lý request | Bình đã duyệt ở PR #41 |
| 8 | Moderation Support (UC-05a) | Bình đã đồng ý phạm vi gợi ý cho admin. Chưa bật cho người dùng thật, cùng điều kiện với dòng 4 và 5 |

## 11. Thứ tự triển khai

1. **Đã xong, AI Service (PR #38):** `ModelProvider`, `FakeProvider`, prompt `draft.v1`, `/internal/v1/draft`.
2. **Đã xong, AI Service (PR #40):** `GeminiProvider`, chạy thử local với dữ liệu giả.
3. **Đã xong, CoreAPI (PR #41):** module `ai`, `UsageLimiter`, `POST /api/v1/ai/drafts`, cập nhật OpenAPI theo quy trình API-01.
4. **Đã xong, frontend (PR #42):** khung "Soạn nháp với AI", mặc định ẩn.
5. **Moderation Support:** `/internal/v1/moderation`, `POST /api/v1/ai/posts/{post_id}/moderation-suggestions` và nút ở danh sách bài chờ duyệt, mặc định tắt.
6. **Tiếp theo:** chạy trọn luồng với Gemini thật và bộ đánh giá ở mục 9. `RedisUsageLimiter` đã có.
7. **Sau đó:** Discussion Assistant ở cả hai phía.
8. **Bàn giao cho Bình:** README, `.env.example`, kết quả test và số đo.
