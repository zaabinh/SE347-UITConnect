# AI Use-Case Inventory

> **Issue:** #7 — [AI-01] Design AI Module Architecture & API Contracts
> **Trạng thái tài liệu:** Draft — chờ review scope (@zaabinh)
> **Phạm vi:** Kiểm kê hiện trạng và đề xuất use case. Tài liệu này **không** mô tả bất kỳ API AI nào là đã triển khai.

## 0. Quy ước trạng thái

| Nhãn | Ý nghĩa |
|---|---|
| **Implemented** | Đang chạy ở backend trên nhánh `develop`, có endpoint thật |
| **Placeholder** | Có trên UI nhưng không có backend tương ứng (mock, nút không có handler, code bị comment) |
| **Marketing copy** | Chỉ là nội dung quảng bá trên landing page |
| **Proposed** | Đề xuất trong issue này, chưa có code |
| **Out-of-scope** | Không làm trong V2 |

---

## 1. Hiện trạng

### 1.1 Backend

- Không có module `ai` trong `backend/app/modules/` và không có router AI nào được đăng ký trong `backend/app/factory.py`.
- Swagger (`/docs`) không có endpoint nào thuộc AI.
- Không có thư viện LLM nào trong `backend/requirements.txt` / `pyproject.toml`.
- Module `feed` có các thuật toán gợi ý dựa trên **thống kê và trọng số** (không dùng LLM, không dùng embedding):

| Endpoint | Cách tính (theo docstring trong `feed/application.py`) | Trạng thái |
|---|---|---|
| `GET /api/posts/feed` | Lọc/sắp xếp theo mode `for-you` / `following` / `trending` | Implemented (non-LLM) |
| `GET /api/posts/trending/suggestions` | Điểm tương tác trong N giờ | Implemented (non-LLM) |
| `GET /api/posts/trending/tags` | Tag xuất hiện nhiều trong N giờ | Implemented (non-LLM) |
| `GET /api/posts/{post_id}/similar` | Trọng số title 20% + content 40% + tags 40% | Implemented (non-LLM) |
| `GET /api/posts/recommendations/collaborative` | Độ tương đồng giữa user (interest tags, tương tác) | Implemented (non-LLM) |
| `GET /api/posts/recommendations/profile` | Khớp interest tags, major, career goal của profile | Implemented (non-LLM) |
| `GET /api/posts/profile/summary`, `/profile/analysis` | Thống kê profile, mức độ hoàn thiện | Implemented (non-LLM) |

> Các endpoint trên **không** thuộc phạm vi thiết kế lại của AI-01. Chúng được liệt kê để tránh nhầm lẫn "đã có AI recommendation".

### 1.2 Frontend

| Vị trí | Hiển thị | Thực tế | Trạng thái |
|---|---|---|---|
| `components/post/PostList.tsx` — nút "AI draft / Gợi ý AI" | Nút trên khung soạn bài | `<button>` không có `onClick`, không gọi API | Placeholder |
| `components/layout/Rightbar.tsx` — mục "AI Suggestions / Recommended reading" | Danh sách bài gợi ý | Sắp xếp phía client theo `likes + comments` trên danh sách bài đã tải, lấy vị trí 3–6; dòng "Matched to #tag and your recent saves" là chữ cố định | Placeholder |
| `components/post/PostCard.tsx` — "AI relevance" | Nhãn trên ảnh bìa | Đoạn JSX đã bị comment, không hiển thị | Placeholder (không hiển thị) |
| `components/landing/Features.tsx` | Smart Threading, AI Moderation, Smart Groups, Content Summaries, Quality Signals | Không có backend | Marketing copy |
| `components/landing/FAQ.tsx`, `Testimonials.tsx` | "AI-powered", AI recommendations, AI moderation, tóm tắt thread | Không có backend | Marketing copy |

> Đề xuất phối hợp với issue #4 (FE-03): ẩn hoặc đổi nhãn các Placeholder/Marketing copy cho đến khi API tương ứng được triển khai.

---

## 2. Use-case matrix

| ID | Use case | Actor | Mục tiêu | Input | Output | Dữ liệu được đọc | Sync / Async | Failure modes chính | Trạng thái |
|---|---|---|---|---|---|---|---|---|---|
| UC-01 | Gợi ý bài viết trên feed | User | Tìm bài liên quan | user_id, filter | Danh sách post | posts, likes, follows, tags, profile | Sync | Thiếu dữ liệu tương tác (cold start) | Implemented (non-LLM) |
| UC-02 | **AI Draft** — gợi ý bản nháp bài viết | User (`require_active_verified_user`) | Viết bài nhanh hơn | topic, key_points, tone, language | title, content, suggested_tags | Chỉ input của user + danh sách tag hiện có | Sync, non-streaming | Provider timeout/lỗi, nội dung bị chặn, vượt quota, AI đang tắt | **Proposed — P0** |
| UC-03 | **AI Discussion Assistant** — tóm tắt thảo luận của một bài | User xem được bài (`require_active_verified_user`) | Nắm nhanh nội dung thread dài | post_id | summary, key_points, sources | Post `active` + comment `active` của post đó, qua hàm đọc có kiểm tra quyền | Sync, non-streaming (MVP) | Không có quyền xem, bài không `active`, thread quá dài, prompt injection trong comment, nguồn trích sai | **Proposed — P1** |
| UC-04 | Semantic tag suggestion | User | Gợi ý tag khi soạn bài | title, content | tags | Danh sách tag | Sync, độ trễ thấp | — | Thuộc issue #9 (TG-01) — dùng chung provider abstraction nếu cần |
| UC-05 | AI Moderation (tự động kiểm duyệt) | Admin / hệ thống | Lọc nội dung xấu | post, comment | nhãn vi phạm | Nội dung chờ duyệt | Async | False positive, thiên lệch | Out-of-scope V2 |
| UC-06 | Smart Groups (ghép nhóm học) | User | Tìm bạn cùng nhóm | profile, kỹ năng | nhóm gợi ý | Dữ liệu profile của nhiều user | Async | Lộ dữ liệu cá nhân | Out-of-scope V2 |
| UC-07 | Quality Signals (chấm chất lượng bài) | Hệ thống | Đánh dấu bài giá trị | post | điểm chất lượng | posts, tương tác | Async | Thiên lệch, khó đánh giá | Out-of-scope V2 |

---

## 3. Chi tiết use case đề xuất

### UC-02 — AI Draft (P0)

- **Luồng chính:** User nhập chủ đề và ý chính → backend sinh bản nháp → FE điền vào form soạn bài → user tự chỉnh sửa → user đăng qua API tạo bài hiện có (`POST /api/posts/`).
- **Không ghi DB:** API AI chỉ trả bản nháp, không tạo bài, không lưu prompt/output.
- **Vẫn qua kiểm duyệt:** Bài đăng từ bản nháp do user thường tạo có `status = "pending"` (theo `posts/domain.initial_status`) → admin duyệt như mọi bài khác. AI không có đường tắt để đăng nội dung công khai.
- **Tag:** `suggested_tags` chuẩn hóa theo `posts/domain.normalize_tags` và ưu tiên tag đã tồn tại; tag mới vẫn đi vào `requested_new_tags` chờ admin như luồng hiện tại.
- **Lý do chọn P0:** Không đọc dữ liệu của người khác → rủi ro quyền riêng tư thấp nhất; phù hợp nút "Gợi ý AI" đang có sẵn trên UI.

### UC-03 — AI Discussion Assistant (P1)

- **Luồng chính:** User mở một bài → bấm "Tóm tắt thảo luận" → backend lấy bài + comment mà user được phép xem → sinh tóm tắt kèm nguồn trích (id comment) → FE hiển thị.
- **Quy tắc dữ liệu (đề xuất, cần review với Bình và Chiều):**
  - Chỉ chạy trên bài `status = "active"`, chặt hơn `posts/domain.require_visible` (hàm này cho tác giả xem cả bài `hidden`/`deleted` của mình).
  - Chỉ đọc comment `active`.
  - Bài/comment không đủ điều kiện được xử lý giống "không tồn tại", không tiết lộ trạng thái.
  - Không dùng `posts/application.get_post_detail` để lấy context vì hàm này ghi thêm `PostView` (làm tăng lượt xem). Cần một hàm đọc chỉ-đọc do module posts cung cấp.
- **Bài share:** Nội dung bài share chép lại toàn bộ bài gốc (`posts/domain.make_shared_post`). Nguồn trích phải ghi cả `original_post_id`.
- **Rủi ro chính:** Prompt injection từ nội dung comment; nguồn trích bịa (mọi `source.id` phải thuộc context đã đưa vào).

---

## 4. Đề xuất ưu tiên

| Ưu tiên | Use case | Lý do |
|---|---|---|
| P0 | UC-02 AI Draft | Đơn giản nhất, không đọc dữ liệu người khác, không ghi DB, khớp UI sẵn có |
| P1 | UC-03 AI Discussion Assistant | Giá trị cao nhưng cần permission-aware retrieval và chống prompt injection |
| — | UC-04 | Do issue #9 phụ trách; chỉ thống nhất provider abstraction |
| Out-of-scope | UC-05, UC-06, UC-07 | Rủi ro cao hoặc cần dữ liệu nhiều user; chưa có yêu cầu đo được |

---

## 5. Câu hỏi mở (cần nhóm chốt)

- [ ] Nhóm duyệt UC-02 (P0) và UC-03 (P1) vào scope V2? — @zaabinh
- [ ] Provider LLM dự kiến (Gemini / OpenAI / khác) và ngân sách mỗi tháng?
- [ ] Format lỗi `/api/v1` (issue #1) có thêm trường mã lỗi dạng máy đọc (`code`) không? Hiện `detail` lúc là chuỗi, lúc là mảng (lỗi `422`).
- [ ] Bài/comment không có quyền xem: trả `403` (như `require_visible` hiện tại) hay `404` (không lộ sự tồn tại)?
- [ ] Hệ thống chưa có rate limit — chấp nhận cơ chế quota riêng cho AI (đếm theo user) không?
- [ ] Với bài share, có kiểm tra lại quyền xem của bài gốc trước khi đưa vào context không?
- [ ] Các Placeholder/Marketing copy về AI trên UI: ẩn hay đổi nhãn cho đến khi triển khai? — phối hợp issue #4