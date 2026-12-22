# UITConnect V2 — Product Context

> Mục đích: cung cấp bối cảnh sản phẩm ổn định cho thành viên và coding agent. Không phải API specification, báo cáo tiến độ hay bản cam kết triển khai.
> Cập nhật: 2026-12-07 | Repository: [zaabinh/SE347-UITConnect](https://github.com/zaabinh/SE347-UITConnect) | Nhánh tích hợp: `develop`.

Đọc tiếp: [ROADMAP.md](ROADMAP.md) để biết thứ tự phát triển; [PROJECT_STATUS.md](PROJECT_STATUS.md) để biết trạng thái và bằng chứng hiện tại. Coding agent bắt đầu từ [AGENTS.md](../AGENTS.md), tra module và các luồng kỹ thuật trong [ARCHITECTURE.md](ARCHITECTURE.md), tra kiểm thử trong [TESTING.md](TESTING.md).

## 1. Product vision

UITConnect là nền tảng cộng đồng sinh viên UIT (VNU-HCM), phát triển trong đồ án SE347. Sản phẩm giúp sinh viên chia sẻ kiến thức, trao đổi ý tưởng, tìm nội dung liên quan đến ngành học và sở thích, kết nối qua tương tác công khai trong cộng đồng có kiểm duyệt.

V2 kế thừa forum hiện có, tập trung vào hai mục tiêu song song: cải thiện trải nghiệm khám phá và tương tác nội dung; nâng chất lượng kỹ thuật từ một đồ án chức năng thành hệ thống có kiến trúc, hợp đồng API, bảo mật, kiểm thử và triển khai nhất quán. AI là công cụ hỗ trợ trải nghiệm, không phải lý do để tăng độ phức tạp hệ thống vô điều kiện.

### Giá trị cốt lõi

| Nhu cầu | Giá trị sản phẩm |
|---|---|
| Chia sẻ kinh nghiệm học tập | Tạo bài, gắn tag, ảnh bìa và trao đổi qua bình luận |
| Khám phá nội dung phù hợp | Feed, tìm kiếm, lọc tag, đề xuất theo nội dung và sở thích |
| Tương tác trong cộng đồng | Like, bookmark, follow, share và thông báo |
| Môi trường đáng tin cậy | Kiểm duyệt, báo cáo, quyền truy cập, quản lý tài khoản |
| Sử dụng thuận tiện | Onboarding rõ ràng, UI responsive, phản hồi nhanh, lỗi có hướng xử lý |

## 2. Đối tượng và vai trò

- **Sinh viên / thành viên:** đăng ký, xác thực, hoàn thành hồ sơ; đọc, đăng, tìm kiếm và tương tác bài viết. Hồ sơ có thông tin học tập, định hướng và interest tags.
- **Admin / người kiểm duyệt:** quản lý bài chờ duyệt, report, user và tag theo quyền backend. Không tự thêm role moderator riêng nếu chưa được duyệt.
- **Khách chưa đăng nhập:** truy cập luồng giới thiệu/xác thực; quyền đọc nội dung do contract và backend policy quyết định, không giả định feed public.

Đây là nhóm người dùng sản phẩm, không phải danh sách quyền RBAC hoàn chỉnh. Agent phải kiểm tra auth dependencies và API hiện hành khi triển khai.

## 3. Product capabilities

| Domain | Phạm vi sản phẩm | Hướng V2 |
|---|---|---|
| Auth & Users | Register, login, logout, hồ sơ, onboarding, session, password reset | Email verification thật, access/refresh lifecycle, rate limit, password policy, OAuth an toàn, redirect thống nhất |
| Posts & Media | Tạo/sửa/xóa bài, cover, tags, share | R2 private media, ownership/validation, lifecycle; avatar sau cover; share tôn trọng quyền bài gốc |
| Comments & Social | Bình luận/reply, like, bookmark, follow | Correctness, idempotency, giao diện đồng bộ trạng thái |
| Feed & Search | Trending, tìm kiếm, lọc, recommendation | Ranking/pagination đúng, SQL optimization, cold-start/evaluation, tag navigation và hashtag search |
| Moderation | Duyệt/từ chối bài, report, quản trị user/tag | Policy nhất quán, không rò rỉ nội dung bị hạn chế |
| Notifications | Thông báo in-app, read/unread | Trigger matrix, email templates, preferences, WebSocket và resync theo giai đoạn |
| AI / Smart Tags | Hỗ trợ tạo và khám phá nội dung | Semantic tag suggestion nhẹ, context có phân quyền; AI Draft/assistant chỉ triển khai khi use case và contract được duyệt |
| Settings | Quản lý tài khoản, bảo mật, thông báo, cá nhân hóa | Trang settings thật kết nối API theo từng domain; không tạo backend Settings monolith |

Bảng mô tả phạm vi nghiệp vụ và đích phát triển, không khẳng định các tính năng đều đã chạy. Trạng thái phải đọc trong PROJECT_STATUS và kiểm tra code thực tế.

### Luồng sản phẩm ưu tiên

1. Đăng ký → xác minh email → đăng nhập → hoàn thành onboarding nếu cần → Feed. Thứ tự chính xác và redirect theo trạng thái server do Thiện/Na chốt; luồng xác minh đang là mục tiêu, không phải baseline đã hoạt động.
2. Chọn ảnh → upload intent → PUT R2 → complete/verify → gửi bài với `cover_media_id` → kiểm duyệt → hiển thị theo visibility. Đây là target flow MD-01.
3. Feed → search/filter/tag → chi tiết bài → like/comment/bookmark/share/follow → thông báo cho đúng người nhận.
4. Người dùng cấu hình thông báo; các email bảo mật thiết yếu không phụ thuộc opt-out community notification.

### Những phần không ưu tiên

Không triển khai direct messaging, online presence, video/document upload, GraphQL/gRPC hoặc microservices chỉ vì xu hướng công nghệ. Không yêu cầu chatbot hoàn chỉnh, fine-tuning LLM, Hybrid RAG hay hạ tầng inference phức tạp trong đợt nền tảng. Không quảng bá feature chưa có backend hoạt động.

## 4. Technical context

| Layer | Baseline / định hướng |
|---|---|
| Frontend | Next.js, React, TypeScript, Tailwind; hướng feature-based architecture |
| Backend | Python, FastAPI, SQLAlchemy; Modular Monolith (router → application/domain → repository) |
| Database | SQL Server, ODBC Driver 18, Alembic; Unit of Work và transaction boundaries |
| API | REST; target `/api/v1`, OpenAPI 3.1 sinh từ application; API-01 đang phát triển trên branch riêng |
| Email | Resend adapter, HTML/plain text; Transactional Outbox worker độc lập |
| Media | Cloudflare R2: 2 private buckets + public assets bucket/môi trường; target, chưa phải baseline merged |
| Realtime | WebSocket, REST resync; Redis Pub/Sub khi cần multi-instance, chưa xác nhận deployment |
| Infrastructure | Docker/Compose, GitHub Actions, Render backend, Vercel frontend, SQL Server/Azure SQL là deployment targets; live deployment phải xác minh riêng |

### Architecture guardrails

- Giữ module boundaries; module khác truy cập qua interface/application contract, không phụ thuộc repository nội bộ tùy tiện.
- Transactional Outbox cung cấp at-least-once; provider idempotency giảm gửi trùng, không hứa exactly-once. Không giữ SQL transaction trong I/O R2/Resend/LLM kéo dài.
- Không tạo baseline Alembic cạnh tranh; migration do người triển khai nghiệp vụ viết, Bình review và triển khai staging/production.
- API/DTO/error/permission thay đổi phải thống nhất API-01 và FE consumer; không tạo nhiều API contract viết tay cạnh tranh.
- Private media chỉ cấp signed URL sau authorization; URL là capability có thể còn hiệu lực sau đổi quyền. Không lưu secret hoặc signed URL trong DB/logs; logo public tách khỏi user media.
- UI business action thiếu backend thật phải ẩn/disable rõ ràng; UI thuần client không bị áp quy tắc này. Không dùng mock để giả thành công production.
- Ưu tiên responsive UX, bounded latency, resource limits, fail-safe behavior và graceful fallback. Chỉ thêm công nghệ khi chứng minh được nhu cầu.

## 5. Ownership

| Thành viên | GitHub | Trách nhiệm |
|---|---|---|
| Bình | `zaabinh` | Tech lead, API/architecture, Cloudflare và deployment, Outbox Worker, DB migration review/deploy, cross-module review |
| Na | `AIVIETNAM-AIO-NguyenNhatAnh` | Frontend architecture, auth UI/redirect/password feedback, API coverage, settings, tag discovery và integration |
| Chiều | `hoaichieu-eng` | Feed/search/recommendation, semantic tag suggestion backend và evaluation |
| Đông | `QuangDong-2006` | R2 adapter, Media API, verification/lifecycle/cleanup, schema và feature migrations; phối hợp Bình/Na |
| Thiện | `Thien-create` | Authentication API, password/session security, Resend adapter; dùng enqueue interface, không phụ trách worker internals |
| Duy | `DuyNgBa` | AI architecture, API proposal, permission-aware retrieval/evaluation |
| Đăng | `hmhdang` | Notification architecture, trigger matrix, HTML email templates, preferences |

Bình cấp secrets qua kênh an toàn: `RESEND_API_KEY`, sender `MAIL_FROM` (phụ thuộc verified sender, không phụ thuộc R2 về kỹ thuật), R2 credentials theo môi trường. Bình + Đông bàn giao `MAIL_LOGO_URL` khi public asset sẵn sàng; thiếu logo không được chặn development. Không chứa giá trị secret trong file này.

## 6. Success criteria

- Người dùng hoàn thành luồng đăng ký/onboarding, đăng bài có media, khám phá và tương tác, nhận thông báo; admin thực hiện moderation đúng quyền.
- Không còn mock trong luồng production quan trọng hoặc endpoint giả thành công.
- API contract, FE consumers, DB migrations và code thống nhất; regression tests và staging smoke tests có bằng chứng.
- R2, auth, notification và recommendation xử lý đúng failure cases; có benchmark trước khi cam kết latency/memory/scale.
- Deployment có cấu hình tách môi trường, CI, migration/runbook và vận hành được; demo thể hiện giá trị sản phẩm thay vì chỉ trình diễn công nghệ.

Chưa có product KPI định lượng hoặc SLO được phê duyệt. Các threshold về latency, adoption, chất lượng recommendation phải chốt bằng baseline và evaluation, không tự bịa số.

## 7. Agent reading map

| Nhiệm vụ | Đọc tiếp |
|---|---|
| Product / scope | File này, ROADMAP, issue tương ứng |
| Implementation | [AGENTS.md](../AGENTS.md), PROJECT_STATUS, issue, branch/diff thực tế, router/DTO/domain/tests |
| Architecture | [ARCHITECTURE.md](ARCHITECTURE.md) (baseline và target diagrams) |
| Tests / release | [TESTING.md](TESTING.md), CI workflow và DoD của issue |
| API | [API_CONTRACT.md](../API_CONTRACT.md) là nguồn duy nhất (sinh từ OpenAPI của app); `docs/openapi/approved-v1.json` là baseline tương thích đã duyệt |
| DB / async | `Database/database.md`, `backend/alembic/README.md`, `backend/alembic/BASELINE_VERIFICATION.md`, `docs/BACKEND_TRANSACTIONS.md` |
| Media | [MD-01 #5](https://github.com/zaabinh/SE347-UITConnect/issues/5), [design trên feature branch](https://github.com/zaabinh/SE347-UITConnect/blob/feature/cloudflare-r2-media-upload/docs/MEDIA_R2_DESIGN_vi.md) |
| Setup / deployment | `README.md`, `docker-compose.yml`, `render.yaml`, `.github/workflows/`, env examples |

Mỗi tài liệu có một nhiệm vụ: Product Context định nghĩa ý định sản phẩm; Architecture giải thích cấu trúc hệ thống; Roadmap xác định thứ tự; Project Status ghi bằng chứng theo thời điểm; Testing mô tả cách kiểm chứng; AGENTS điều phối cách agent đọc và sửa repo. Không nhân bản API, schema hay runbook hiện có.

Nguồn: README và code tại `develop` snapshot `12fafea`; GitHub issues #1–#9, API candidate `a28fd49`, Media design `7998ab1`, và các quyết định nhóm đã trao đổi. Khi mâu thuẫn, kiểm tra nhánh mục tiêu và quyết định mới nhất có bằng chứng; không sửa source chỉ để khớp tài liệu cũ.
