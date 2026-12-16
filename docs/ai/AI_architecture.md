# AI Module Architecture
 
> **Issue:** #7 — [AI-01] Design AI Module Architecture & API Contracts
> **Trạng thái tài liệu:** Draft — **Proposed**, chưa có code triển khai
> **Phụ thuộc:** Scope trong [`AI_USE_CASES.md`](AI_USE_CASES.md) (chờ @zaabinh chốt) · Chuẩn API `/api/v1` của issue #1
> **Phạm vi chi tiết:** UC-02 AI Draft (P0). UC-03 Discussion Assistant (P1) mô tả ở mức luồng dữ liệu, chi tiết sau khi scope được duyệt.
 
---
 
## 1. Mục tiêu và giới hạn
 
**Mục tiêu**
- Thêm năng lực AI vào backend mà **giữ nguyên Modular Monolith** hiện tại.
- Module AI có ranh giới rõ, **không đọc trực tiếp bảng/repository** của module khác.
- Không phụ thuộc một nhà cung cấp LLM cụ thể; đổi provider không phải sửa use case.
- Có thể tách AI thành service độc lập sau này mà không đổi API công khai.
 
**Không thuộc phạm vi (Non-goals)**
- Không triển khai chatbot/LLM hoàn chỉnh trong issue này.
- Không dùng microservices, gRPC, GraphQL, message queue mới.
- Không thay thế các thuật toán gợi ý non-LLM của module `feed`.
- Không tự động đăng bài, sửa bài hay kiểm duyệt nội dung bằng AI.
 
---
 
## 2. Nguyên tắc thiết kế
 
| # | Nguyên tắc | Lý do (từ khảo sát code hiện tại) |
|---|---|---|
| P1 | Theo đúng cấu trúc `router → application → domain → repository` của các module hiện có | Nhất quán với `posts`, `comments`, `feed`... |
| P2 | AI chỉ đọc dữ liệu module khác qua **hàm public chỉ-đọc, có kiểm tra quyền** | `posts/application.get_post_detail` ghi thêm `PostView` nên không tái sử dụng được |
| P3 | Không module nào import `ai` | Tránh phụ thuộc vòng; tắt/gỡ AI không ảnh hưởng phần còn lại |
| P4 | **Không giữ transaction DB trong lúc chờ LLM** | Gọi LLM mất nhiều giây; `UnitOfWork` giữ kết nối DB suốt khối `with` |
| P5 | Lỗi của provider luôn được đổi thành `ApplicationError` với thông báo an toàn | Giống cách `core/exceptions.py` đang che lỗi `500` |
| P6 | Mặc định không lưu prompt/output | Giảm rủi ro quyền riêng tư; chỉ ghi metadata |
| P7 | AI tắt được bằng cấu hình (`AI_ENABLED`) | Kiểm soát chi phí, an toàn khi provider gặp sự cố |
 
---
 
## 3. Vị trí trong hệ thống
 
### 3.1 Context
 
```mermaid
flowchart LR
    U["Sinh viên / Admin"] --> FE["Next.js web client"]
    FE -->|"REST + JWT"| API["FastAPI Modular Monolith"]
    API --> DB[("SQL Server")]
    API -->|"HTTPS, có timeout"| LLM["LLM Provider bên ngoài"]
```
 
### 3.2 Container / module
 
```mermaid
flowchart TB
    FE["Next.js"] -->|"/api/v1/ai/..."| AIR
    subgraph API["FastAPI — Modular Monolith"]
        direction TB
        AIR["ai.router"] --> AIA["ai.application"]
        AIA --> AID["ai.domain"]
        AIA --> PORTS["ai.ports: ModelProvider, ContextSource"]
        PORTS -.->|"implemented by"| PROV["ai.providers"]
        PORTS -.->|"implemented by"| CTX["ai.context"]
        CTX --> PAPI["posts.public_api (chỉ đọc)"]
        CTX --> CAPI["comments.public_api (chỉ đọc)"]
        AIR --> AUTH["auth.dependencies"]
        PAPI --> PDB["posts.repository"]
        CAPI --> CDB["comments.repository"]
    end
    PROV -->|"HTTPS"| LLM["LLM Provider"]
    PDB --> DB[("SQL Server")]
    CDB --> DB
```
 
---
 
## 4. Cấu trúc module `ai` (đề xuất)
 
```text
backend/app/modules/ai/
├── __init__.py
├── router.py          HTTP: auth, validate DTO, gọi application, map status code
├── schemas.py         DTO request/response (Pydantic)
├── application.py     Use case: generate_draft, summarize_discussion
├── domain.py          Luật thuần: giới hạn độ dài, kiểm tra output, chọn context
├── ports.py           Interface: ModelProvider, ContextSource, UsageLimiter
├── providers/
│   ├── fake.py        Provider giả cho test/dev, không gọi mạng
│   └── <vendor>.py    Provider thật (chọn ở ADR-0002)
├── context.py         Lấy context qua public API của posts/comments
├── prompts/
│   ├── draft.v1.md
│   └── discussion_summary.v1.md
├── safety.py          Lọc input/output, đánh dấu nội dung người dùng trong prompt
└── telemetry.py       Ghi metadata: latency, token, prompt_version, status
```
 
| Lớp | Được làm | Không được làm |
|---|---|---|
| `router.py` | Nhận request, `Depends(require_active_verified_user)`, gọi 1 hàm application | Chứa logic nghiệp vụ, gọi provider |
| `application.py` | Điều phối: kiểm tra quota → lấy context → dựng prompt → gọi provider → kiểm tra output → trả DTO | Truy vấn SQL trực tiếp, import repository module khác |
| `domain.py` | Hàm thuần, ném `ApplicationError` | Import FastAPI, SQLAlchemy, HTTP client |
| `providers/*` | Gọi API của nhà cung cấp, đổi lỗi vendor thành lỗi chung | Biết về user, post, quyền |
| `context.py` | Gọi `posts.public_api` / `comments.public_api` | Query bảng `posts`, `comments` trực tiếp |
 
---
 
## 5. Quy tắc phụ thuộc
 
```mermaid
flowchart LR
    AI["ai"] --> AUTH["auth.dependencies"]
    AI --> PAPI["posts.public_api"]
    AI --> CAPI["comments.public_api"]
    AI --> CORE["core: config, exceptions"]
    POSTS["posts"] -.-x|"KHÔNG import"| AI
    FEED["feed"] -.-x|"KHÔNG import"| AI
    NOTI["notifications"] -.-x|"KHÔNG import"| AI
```
 
| Từ `ai` tới | Cho phép? | Cách |
|---|---|---|
| `auth.dependencies` | Có | `require_active_verified_user`, `require_role` |
| `core.config`, `core.exceptions` | Có | `settings`, `ApplicationError`, `ConfigurationError` |
| `posts`, `comments` | Có, **chỉ qua `public_api`** | Hàm chỉ-đọc, nhận `viewer`, tự kiểm tra quyền |
| `posts.repository`, `comments.repository`, model ORM | **Không** | — |
| `users` | Chưa cần cho UC-02/UC-03 | Nếu cần sau này: qua `users.public_api`, không lấy email/mật khẩu |
| `notifications` | Chưa cần | Nếu cần: qua outbox, không gọi đồng bộ |
| Module khác → `ai` | **Không** | Module khác không cần biết AI tồn tại |
 
### 5.1 Hàm public chỉ-đọc cần module posts/comments cung cấp (đề xuất)
 
Owner của module posts/comments triển khai; AI chỉ đặt yêu cầu. Chữ ký minh họa:
 
```python
def get_visible_post_for_ai(db, viewer, post_id) -> PostSnapshot | None: ...
def list_visible_comments_for_ai(db, viewer, post_id, limit) -> list[CommentSnapshot]: ...
```
 
Yêu cầu:
- Chỉ trả bài `status = "active"` và comment `active`; ngoài ra trả `None`/bỏ qua.
- **Không ghi DB** (không tạo `PostView`, không cập nhật thống kê).
- Trả về snapshot gồm các trường cần thiết (`id`, `title`, `content`, `tags`, `original_post_id`, `author_display_name`), không trả model ORM, không trả email.
 
---
 
## 6. Interface (ports)
 
Chữ ký minh họa, không phải code triển khai:
 
```python
class ModelProvider(Protocol):
    def generate(self, request: ModelRequest, *, timeout_s: float) -> ModelResult: ...
 
 
@dataclass(frozen=True)
class ModelRequest:
    system_prompt: str
    user_content: str
    max_output_tokens: int
    temperature: float
 
 
@dataclass(frozen=True)
class ModelResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    latency_ms: int
 
 
class ModelProviderError(Exception): ...
class ModelProviderTimeout(ModelProviderError): ...
class ModelProviderRejected(ModelProviderError): ...
 
 
class UsageLimiter(Protocol):
    def check_and_consume(self, user_id: str, feature: str) -> None: ...
```
 
- Use case chỉ biết `ModelProvider`, không biết vendor nào → đổi provider = thêm file trong `providers/` + đổi cấu hình.
- `FakeProvider` trả kết quả cố định → test chạy không cần API key, không tốn tiền.
- Tiền lệ trong repo: `auth/email_service.py` gọi Resend bằng HTTP có `timeout=20` và key nằm trong `settings` → provider AI làm tương tự.
 
---
 
## 7. Luồng dữ liệu — UC-02 AI Draft (P0)
 
### 7.1 Sequence
 
```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant FE as Next.js
    participant R as ai.router
    participant A as ai.application
    participant L as UsageLimiter
    participant D as ai.domain / safety
    participant P as ModelProvider
    participant T as telemetry
 
    U->>FE: Nhập topic, key_points, bấm "Gợi ý AI"
    FE->>R: POST /api/v1/ai/drafts (Bearer token)
    R->>R: require_active_verified_user, validate DTO
    R->>A: generate_draft(user, payload)
    A->>A: AI_ENABLED? (nếu không → 503)
    A->>L: check_and_consume(user, "draft")
    L-->>A: OK hoặc 429
    A->>D: validate input, dựng prompt draft.v1
    A->>P: generate(request, timeout_s=15)
    alt Thành công
        P-->>A: ModelResult
        A->>D: kiểm tra output, chuẩn hóa tags
        A->>T: ghi metadata (status=ok)
        A-->>R: DraftResponse
        R-->>FE: 200 + draft
        FE->>U: Điền vào form soạn bài
    else Timeout / lỗi provider
        P-->>A: ModelProviderTimeout / ModelProviderError
        A->>T: ghi metadata (status=error)
        A-->>R: ApplicationError 504 / 502
        R-->>FE: Lỗi, thông báo an toàn
    end
    Note over U,FE: User tự sửa rồi đăng qua POST /api/posts/ → status "pending" → admin duyệt
```
 
### 7.2 Đặc tính
 
| Thuộc tính | Quyết định | Lý do |
|---|---|---|
| Sync / Async | **Sync**, request–response | Người dùng chờ kết quả ngay; không cần worker |
| Streaming | **Không** ở MVP (ADR-0003) | Đơn giản hóa FE/BE và kiểm tra output trước khi trả |
| Timeout | Gọi provider tối đa **15 giây**; FE chờ tối đa ~20 giây | Tránh request treo |
| Cancellation | FE hủy bằng `AbortController` khi user đóng form; backend dừng chờ khi hết timeout | Request sync không hủy giữa chừng phía server được, timeout là chốt chặn |
| Retry | **Không tự retry** phía server ở MVP | Tránh nhân đôi chi phí và độ trễ; user bấm lại |
| DB | **Không ghi**; chỉ đọc danh sách tag (transaction ngắn, đóng trước khi gọi LLM) | Nguyên tắc P4 |
| Idempotency | Không cần | Không có side effect |
 
### 7.3 Ánh xạ lỗi (chờ chốt format với issue #1)
 
| Tình huống | HTTP | `detail` (an toàn) | Mã đề xuất (`code`, nếu #1 chấp nhận) |
|---|---|---|---|
| Không có/sai token | 401 | Theo `auth.dependencies` | — |
| User inactive / chưa hoàn thiện profile / bị ban | 403 | Theo `auth.dependencies` | — |
| Input không hợp lệ | 422 | Theo validation handler | `VALIDATION_ERROR` |
| Input/output bị chặn bởi safety | 422 | "Nội dung không thể xử lý." | `AI_CONTENT_BLOCKED` |
| Vượt quota | 429 | "Bạn đã dùng hết lượt AI, thử lại sau." | `AI_RATE_LIMITED` |
| Provider lỗi | 502 | "Dịch vụ AI tạm thời gặp sự cố." | `AI_PROVIDER_ERROR` |
| AI đang tắt / thiếu cấu hình | 503 | "Tính năng AI hiện không khả dụng." | `AI_DISABLED` |
| Provider timeout | 504 | "Dịch vụ AI phản hồi quá lâu." | `AI_PROVIDER_TIMEOUT` |
 
Không bao giờ trả nguyên văn lỗi của provider ra client.
 
---
 
## 8. Luồng dữ liệu — UC-03 Discussion Assistant (P1, chờ duyệt scope)
 
```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant R as ai.router
    participant A as ai.application
    participant C as ai.context
    participant PA as posts.public_api
    participant CA as comments.public_api
    participant P as ModelProvider
 
    U->>R: POST /api/v1/ai/posts/{post_id}/discussion-summary
    R->>A: summarize_discussion(user, post_id)
    A->>C: load_context(user, post_id)
    C->>PA: get_visible_post_for_ai(viewer, post_id)
    PA-->>C: PostSnapshot hoặc None
    alt Không có quyền / bài không active
        C-->>A: None
        A-->>R: ApplicationError (403/404 — chờ chốt)
    else Có quyền
        C->>CA: list_visible_comments_for_ai(viewer, post_id, limit)
        CA-->>C: CommentSnapshot[]
        Note over C: Transaction đọc kết thúc tại đây
        C-->>A: context + danh sách id được phép trích
        A->>P: generate(prompt có đánh dấu nội dung người dùng)
        P-->>A: ModelResult
        A->>A: Kiểm tra mọi source.id thuộc context, loại nguồn bịa
        A-->>R: Summary + sources
    end
```
 
Điểm khác UC-02: có đọc dữ liệu của người khác → cần **permission-aware retrieval**, **chống prompt injection** (nội dung comment là dữ liệu, không phải chỉ thị) và **kiểm tra nguồn trích**. Chi tiết ở phần Security (bước tiếp theo), cần review với Bình và Chiều.
 
---
 
## 9. Quản lý prompt
 
- Prompt lưu thành file trong `ai/prompts/`, tên có version: `draft.v1.md`, `draft.v2.md`.
- Mỗi response và log metadata đều có `prompt_version` để so sánh chất lượng khi đổi prompt.
- Đổi prompt = PR riêng, kèm kết quả chạy bộ test đánh giá (phần Evaluation).
- Nội dung người dùng luôn đặt trong khối đánh dấu riêng, tách khỏi chỉ thị hệ thống.
 
---
 
## 10. Cấu hình (thêm vào `core/config.py` khi triển khai)
 
| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `AI_ENABLED` | `false` | Tắt/bật toàn bộ API AI |
| `AI_PROVIDER` | `fake` | `fake` hoặc tên provider thật |
| `AI_API_KEY` | rỗng | Kiểu `SecretStr`; thiếu khi `AI_ENABLED=true` và provider thật → `ConfigurationError` khi khởi động |
| `AI_MODEL` | — | Tên model |
| `AI_TIMEOUT_SECONDS` | `15` | Timeout gọi provider |
| `AI_MAX_OUTPUT_TOKENS` | `800` | Giới hạn độ dài output |
| `AI_DRAFT_QUOTA_PER_HOUR` | `10` | Quota mỗi user (ADR-0004) |
 
Giá trị cụ thể là đề xuất ban đầu, chốt sau khi chọn provider và ngân sách.
 
---
 
## 11. Hiệu năng và đồng thời
 
- Các endpoint hiện tại là hàm `def` đồng bộ; FastAPI chạy chúng trong threadpool. Một request AI chờ LLM ~5–15 giây sẽ chiếm một thread trong thời gian đó.
- Quota theo user và timeout giới hạn số thread bị chiếm cùng lúc. Nếu lưu lượng AI tăng, phương án là chuyển riêng router AI sang `async def` với HTTP client bất đồng bộ — không ảnh hưởng module khác.
- Không giữ kết nối DB trong lúc chờ LLM (nguyên tắc P4) để không cạn connection pool.
 
---
 
## 12. Lộ trình tách thành service độc lập (khi có nhu cầu đo được)
 
1. Giữ nguyên contract `/api/v1/ai/...`.
2. Chuyển `ai/` sang service riêng; `posts.public_api` / `comments.public_api` được expose thành API nội bộ.
3. `ai.context` đổi implementation từ gọi hàm sang gọi HTTP — use case và DTO không đổi.
 
Điều kiện cân nhắc tách: lưu lượng AI ảnh hưởng độ trễ các API khác, hoặc cần scale/deploy AI độc lập. Hiện chưa có điều kiện nào.
 
---
 
## 13. Phần sẽ bổ sung
 
| Nội dung | Nơi ghi nhận | Trạng thái |
|---|---|---|
| API Contract chi tiết (DTO, ví dụ payload) | Đề xuất trong PR này → Bình đưa vào `docs/API_CONTRACT.md` (issue #1) | Bước tiếp theo |
| Threat model, privacy, retention, provenance | `AI_ARCHITECTURE.md` — mục Security | Bước tiếp theo |
| Evaluation, latency/cost, observability | `AI_ARCHITECTURE.md` — mục Evaluation | Bước tiếp theo |
 
---
 
## 14. Quyết định mở (ADR)
 
| ADR | Câu hỏi | Đề xuất hiện tại |
|---|---|---|
| ADR-0001 | Đặt AI ở đâu? | Module `ai` trong Modular Monolith, giao tiếp qua `public_api` |
| ADR-0002 | Provider nào? Trừu tượng hóa thế nào? | Interface `ModelProvider`; vendor chọn theo ngân sách |
| ADR-0003 | Streaming hay không? | Non-streaming ở MVP |
| ADR-0004 | Rate limit / quota thế nào khi hệ thống chưa có? | Quota theo user cho từng tính năng; nơi lưu chờ chốt |
| ADR-0005 | Không có quyền xem → 403 hay 404? | Chờ Bình (issue #1) |
 