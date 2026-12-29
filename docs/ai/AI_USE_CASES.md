# AI Use-Case Inventory

> **Issue:** #7 — [AI-01] Extract Shared AI Service, Model Serving & API Contracts
> **Trạng thái tài liệu:** Scope đã được @zaabinh duyệt trong review PR #11. Hiện trạng đối chiếu với `develop` tại `3aaa238`, ngày 27/12/2026
> **Phạm vi:** Kiểm kê hiện trạng và đề xuất use case. API AI đã triển khai chỉ có AI Draft, mặc định tắt.

## 0. Quy ước trạng thái

| Nhãn | Ý nghĩa |
|---|---|
| **Implemented** | Đang chạy ở backend trên nhánh `develop`, có endpoint thật |
| **Placeholder** | Có trên UI nhưng không có backend tương ứng (mock, nút không có handler, code bị comment) |
| **Marketing copy** | Chỉ là nội dung quảng bá trên landing page |
| **Đã duyệt, chưa triển khai** | Bình đã duyệt scope, chưa có code |
| **Out-of-scope** | Không làm trong V2 |

---

## 1. Hiện trạng

### 1.1 Backend và AI Service

- CoreAPI có module `ai` với `POST /api/v1/ai/drafts` (PR #41), mặc định tắt bằng `AI_DRAFT_ENABLED`.
- Module `ai` có `POST /api/v1/ai/posts/{post_id}/moderation-suggestions` cho admin, mặc định tắt bằng `AI_MODERATION_ENABLED`.
- Quota AI ở staging và production đếm trong Redis dùng chung (`RedisUsageLimiter`). Thiếu `REDIS_URL` hoặc Redis lỗi thì endpoint AI trả 503.
- `ai-service/` đã có embedding (PR #29) và runtime riêng cho generation (PR #30). Semantic search dùng `AIServiceClient` (PR #32), mặc định tắt.
- AI Service có endpoint nội bộ `/internal/v1/draft` và `/internal/v1/moderation` chạy với provider giả hoặc Gemini, mặc định tắt. Chưa có Discussion.
- Với cấu hình mặc định, feed và recommendation dùng thống kê, trọng số và độ tương đồng văn bản:

| Endpoint | Trạng thái |
|---|---|
| `GET /api/v1/feed` | Implemented (non-LLM). Hybrid ranking và semantic search có feature flag, mặc định tắt |
| `GET /api/v1/recommendations/trending`, `/collaborative`, `/profile` | Implemented (non-LLM) |
| `GET /api/v1/recommendations/posts/{post_id}/similar` | Implemented (non-LLM) |
| `GET /api/v1/recommendations/profile-summary`, `/profile-analysis` | Implemented (non-LLM) |
| `GET /api/v1/tags/trending` | Implemented (non-LLM) |
| `POST /api/v1/ai/drafts` | Implemented (Gemini), mặc định tắt |
| `POST /api/v1/ai/posts/{post_id}/moderation-suggestions` | Implemented (Gemini), chỉ admin, mặc định tắt |

### 1.2 Frontend

| Vị trí | Trạng thái |
|---|---|
| Nút "AI draft" và các gợi ý AI giả trên feed | Đã gỡ ở FE-03 (#4) |
| Khung "Soạn nháp với AI" ở trang tạo bài (`features/ai/AiDraftPanel.tsx`) | Gọi API thật. Mặc định ẩn, chỉ hiện khi build với `NEXT_PUBLIC_AI_DRAFT_ENABLED=true` |
| Nút "Nhờ AI xem trước" ở danh sách bài chờ duyệt (`features/ai/AiModerationPanel.tsx`) | Gọi API thật. Mặc định ẩn, chỉ hiện khi build với `NEXT_PUBLIC_AI_MODERATION_ENABLED=true` |
| `features/landing/components/Features.tsx`, `FAQ.tsx`, `Testimonials.tsx` | Còn nội dung quảng bá AI trong code nhưng không được mount trên landing page, theo `docs/development/FE03_UI_AUDIT.md` |

---

## 2. Use-case matrix

| ID | Use case | Actor | Mục tiêu | Input | Output | Dữ liệu được đọc | Sync / Async | Failure modes chính | Trạng thái |
|---|---|---|---|---|---|---|---|---|---|
| UC-01 | Gợi ý bài viết trên feed | User | Tìm bài liên quan | user_id, filter | Danh sách post | posts, likes, follows, tags, profile | Sync | Thiếu dữ liệu tương tác (cold start) | Implemented (non-LLM) |
| UC-02 | **AI Draft** — gợi ý bản nháp bài viết | User (`require_active_verified_user`) | Viết bài nhanh hơn | topic, key_points, tone, language | title, content, suggested_tags | Chỉ input của user + danh sách tag hiện có | Sync, non-streaming | Provider timeout/lỗi, nội dung bị chặn, vượt quota, AI đang tắt | **Implemented — P0, mặc định tắt** |
| UC-03 | **AI Discussion Assistant** — tóm tắt thảo luận của một bài | User xem được bài (`require_active_verified_user`) | Nắm nhanh nội dung thread dài | post_id | summary, key_points, sources | Post `active` + comment `active` của post đó. Bài share cần cả bài gốc `active` | Sync, non-streaming (MVP) | Không có quyền xem, bài không `active`, thread quá dài, prompt injection trong comment, nguồn trích sai | **Đã duyệt — P1, chưa triển khai** |
| UC-04 | Semantic tag suggestion | User | Gợi ý tag khi soạn bài | title, content | tags | Danh sách tag | Sync, độ trễ thấp | — | Thuộc issue #9 (TG-01), dùng embedding trong AI Service chung |
| UC-05a | **AI Moderation Support** — gợi ý cho admin khi duyệt bài | Admin | Biết chỗ cần chú ý trước khi đọc bài | post_id, language | summary, flags (nhãn, đoạn trích, lý do) | Title, content, tag của một bài `pending` | Sync, do admin bấm | False positive, bỏ sót, thiên lệch, prompt injection trong bài, bài bị sửa trong lúc chờ | **Implemented, mặc định tắt** |
| UC-05b | AI Moderation tự động (tự duyệt, từ chối hoặc ẩn) | Hệ thống | Lọc nội dung xấu | post, comment | quyết định | Nội dung chờ duyệt | Async | False positive, thiên lệch | Out-of-scope V2 |
| UC-06 | Smart Groups (ghép nhóm học) | User | Tìm bạn cùng nhóm | profile, kỹ năng | nhóm gợi ý | Dữ liệu profile của nhiều user | Async | Lộ dữ liệu cá nhân | Out-of-scope V2 |
| UC-07 | Quality Signals (chấm chất lượng bài) | Hệ thống | Đánh dấu bài giá trị | post | điểm chất lượng | posts, tương tác | Async | Thiên lệch, khó đánh giá | Out-of-scope V2 |

---

## 3. Chi tiết use case đã duyệt

### UC-02 — AI Draft (P0)

- **Luồng chính:** User nhập chủ đề và ý chính → backend sinh bản nháp → user xem trước rồi đưa vào form soạn bài → user tự chỉnh sửa → user đăng qua API tạo bài hiện có (`POST /api/v1/posts`).
- **Không ghi DB:** API AI chỉ trả bản nháp, không tạo bài, không lưu prompt/output.
- **Vẫn qua kiểm duyệt:** Bài đăng từ bản nháp do user thường tạo có `status = "pending"` (theo `posts/domain.initial_status`) → admin duyệt như mọi bài khác. AI không có đường tắt để đăng nội dung công khai.
- **Tag:** `suggested_tags` chỉ gồm tag đã tồn tại. User vẫn có thể tự đề nghị tag mới theo luồng hiện tại.
- **Lý do chọn P0:** Không đọc dữ liệu của người khác nên rủi ro quyền riêng tư thấp nhất.

### UC-03 — AI Discussion Assistant (P1)

- **Luồng chính:** User mở một bài → bấm "Tóm tắt thảo luận" → backend lấy bài + comment mà user được phép xem → sinh tóm tắt kèm nguồn trích (id comment) → FE hiển thị.
- **Quy tắc dữ liệu (Bình đã chốt trong review PR #11):**
  - Chỉ đọc bài và comment công khai, còn hiệu lực (`active`).
  - Bài share cần kiểm tra bài gốc. Bài gốc không còn `active` thì không tóm tắt.
  - Không truy cập trực tiếp repository của module khác.
  - Lỗi quyền xem theo API contract: bài đã xóa trả 404, bài chưa duyệt trả 403 với người không có quyền.
- **Rủi ro chính:** Prompt injection từ nội dung comment; nguồn trích bịa (mọi `source.id` phải thuộc context đã đưa vào).

### UC-05a — AI Moderation Support

- **Luồng chính:** Admin mở danh sách bài chờ duyệt → bấm "Nhờ AI xem trước" ở một bài → AI trả tóm tắt và các chỗ cần chú ý → admin tự đọc bài rồi duyệt hoặc từ chối bằng nút hiện có.
- **AI không quyết định:** Kết quả không có "nên duyệt" hoặc "nên từ chối". API không đổi trạng thái bài, không ghi DB và không thông báo cho tác giả.
- **Nhãn:** Dùng chung sáu lý do của report (`spam`, `harassment`, `hate_speech`, `violence`, `misinformation`, `other`).
- **Đoạn trích:** CoreAPI chỉ giữ đoạn trích có thật trong phần đã gửi. Nhãn không có đoạn trích hợp lệ vẫn hiển thị kèm lý do.
- **Dữ liệu gửi đi:** Title, content và tag. Không gửi thông tin tác giả hoặc ảnh. Ở bài share, CoreAPI chỉ bỏ đúng dòng ghi nguồn do hệ thống tạo; dòng tương tự do người đăng tự viết vẫn được gửi, để không ai giấu được nội dung khỏi AI.
- **Giới hạn:** AI chỉ đọc 8000 ký tự đầu, không xem ảnh, có thể sai hoặc bỏ sót. Danh sách nhãn trống không có nghĩa là bài hợp lệ.
- **Trước khi bật cho người dùng thật:** Cần gói Gemini trả phí, báo cho người đăng biết bài có thể được AI đọc và chốt cách xử lý người dùng dưới 18 tuổi.

---

## 4. Thứ tự ưu tiên

| Ưu tiên | Use case | Lý do |
|---|---|---|
| P0 | UC-02 AI Draft | Đơn giản nhất, không đọc dữ liệu người khác, không ghi DB |
| P1 | UC-03 AI Discussion Assistant | Giá trị cao nhưng cần permission-aware retrieval và chống prompt injection |
| — | UC-04 | Do issue #9 phụ trách, dùng chung AI Service |
| Bổ sung | UC-05a AI Moderation Support | Hỗ trợ admin, không tự quyết định, dùng lại hạ tầng của AI Draft |
| Out-of-scope | UC-05b, UC-06, UC-07 | Rủi ro cao hoặc cần dữ liệu nhiều user; chưa có yêu cầu đo được |

---

## 5. Quyết định

| Câu hỏi ban đầu | Kết quả |
|---|---|
| Scope V2 | UC-02 (P0) và UC-03 (P1) được duyệt. Bổ sung UC-05a ngày 27/12/2026, chỉ gợi ý cho admin |
| Provider | Gemini API, cấu hình qua biến môi trường |
| Format lỗi | `ProblemDetails` có trường `code` |
| 403 hay 404 | Theo quy tắc quyền hiển thị trong `docs/API_CONTRACT.md` |
| Quota | Redis, theo user và toàn hệ thống |
| Bài share | Phải kiểm tra bài gốc |
| UI placeholder | Đã ẩn hoặc gỡ ở #4 |

Trạng thái các quyết định nằm ở mục 10 của [AI_architecture.md](AI_architecture.md).
