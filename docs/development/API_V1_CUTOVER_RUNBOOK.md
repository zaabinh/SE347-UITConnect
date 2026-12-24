# Runbook: chuyển sang API v1 và hoàn tất checklist triển khai

> Phụ trách chính: Bình (DevOps). Phối hợp: Na (frontend), maintainer từng domain theo [API_CONTRACT.md mục 19](../API_CONTRACT.md#19-phân-công-bảo-trì-api-api-maintainers).
> Phạm vi: bản `develop` sau khi merge PR #12 (API v1) và PR #14 (MD-01 R2 primitives). Hiện trạng ghi theo lần rà soát ngày 16/12/2026; kiểm tra lại trước khi thực hiện.

Tài liệu gồm hai việc:

1. **Cutover API v1:** đưa backend và frontend mới lên cùng một đợt, vì v1 không giữ route cũ.
2. **Checklist triển khai (mục 21 của contract):** chuyển các mục Pending thành Passed, Failed hoặc N/A, kèm bằng chứng.

---

## 0. Hiện trạng đã kiểm tra

| Hạng mục | Hiện trạng | Ảnh hưởng |
|---|---|---|
| Schema DB | `develop` có ba revision Alembic: `20261119_01_baseline`, `20261119_02_outbox` và **`20261122_03_media`** (thêm từ PR #14) | Cutover **có một migration mới**, phải chạy **trước** khi deploy backend. Chi tiết ở mục 1.5. |
| Route | Backend v1 chỉ đăng ký `/api/v1/...`. Route cũ (`/auth/...`, `/api/...`) bị bỏ, sẽ trả 404 | Frontend cũ sẽ hỏng ngay khi backend mới lên. |
| Frontend | `NEXT_PUBLIC_API_URL` là origin, không kèm `/api/v1`. Client tự ghép `/api/v1`. Biến này bị gắn cứng vào bundle lúc build | Phải **build lại** frontend sau khi đặt biến; đổi env runtime không có tác dụng. |
| [render.yaml](../../render.yaml) | Chỉ có web service (plan `free`). Không có `preDeployCommand`, không có service Outbox worker, chưa khai báo `RESEND_API_KEY` và `MAIL_FROM` | Migration phải chạy riêng. Email quên mật khẩu được đưa vào Outbox nhưng **không có worker gửi** trên Render. |
| [database-migrations.yml](../../.github/workflows/database-migrations.yml) | Chạy tay (`workflow_dispatch`) với environment `staging` hoặc `production`; chỉ hỗ trợ lệnh `upgrade` | Repo **chưa có GitHub Environment nào**, nên workflow chưa có secret `DATABASE_URL` để chạy. |
| Baseline OpenAPI | `docs/openapi/approved-v1.json` đã được Bình duyệt (15/12/2026); biến `API_CONTRACT_BASELINE_COMMIT` trỏ tới commit chứa snapshot | Release gate so mọi PR với baseline này. Nếu PR #12 được squash khi merge, phải trỏ lại biến sang commit trên `develop`. |
| Upload | Ảnh vẫn lưu trên ổ đĩa container (`UPLOAD_DIR=uploads`). PR #14 chỉ thêm primitives R2 (model, policy, storage, verification), **chưa nối vào HTTP**, nên chưa cần env R2 | Render free không có ổ đĩa lưu bền: ảnh **mất sau mỗi lần deploy hoặc restart**, cho tới khi R2 được tích hợp vào router (MD-01 #5). |
| Tài liệu cũ | PR #12 xóa `docs/API_ENDPOINTS.md` | Đã chuyển mọi tham chiếu sang `docs/API_CONTRACT.md`. |

---

## 1. Việc 1: Cutover API v1

### 1.1 Vì sao phải deploy cùng đợt

Mục 15 và mục 17 của contract định nghĩa v1 là thay đổi **phá vỡ tương thích, có phối hợp**:

- Toàn bộ path chuyển sang namespace `/api/v1`.
- Method thay đổi: toggle like/bookmark thành `PUT`/`DELETE .../me`, cập nhật dùng `PATCH`, follow dùng `PUT`.
- Lỗi trả về dạng `ProblemDetails` thay cho `{"detail": ...}`. Status code đổi (create 201, forgot-password 202, delete/logout 204).
- `GET /posts/{id}` không còn tự ghi lượt xem; frontend phải gọi `POST .../views`.

Contract không giữ route chuyển tiếp (alias), nên:

- Backend mới + frontend cũ: hầu hết request trả 404 hoặc parse lỗi.
- Frontend mới + backend cũ: tương tự.

Repo không có client bên ngoài nào khác, nên chọn **cutover một lần, có cửa sổ bảo trì ngắn** thay vì giữ alias.

### 1.2 Điều kiện trước khi bắt đầu

- [x] PR #12 và PR #14 đã merge vào `develop`; CI xanh, gồm cả bước kiểm tra migration trên SQL Server 2022.
- [ ] Bình đã review migration `20261122_03_media` (bảng `media`, cột `posts.cover_media_id`, FK, hai unique filtered index).
- [ ] Đã xác định Render và Vercel deploy từ nhánh nào và có bật auto-deploy hay không (xem trong dashboard; `render.yaml` không khai báo).
- [ ] Đã ghi lại **bản đang chạy** để rollback: commit/deploy ID trên Render, deployment ID trên Vercel, giá trị env hiện tại (chỉ ghi tên biến và nơi lưu, không chép secret).
- [ ] Đã backup Azure SQL (point-in-time restore hoặc export) và ghi lại thời điểm. **Bắt buộc** vì đợt này có migration.
- [ ] Đã tạo GitHub Environment `production` (và `staging` nếu có), với các secret: `DATABASE_URL`, `JWT_SECRET_KEY`, `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS`.
- [ ] Có tài khoản test đã hoàn thành profile, cộng một tài khoản admin test.
- [ ] Đã báo nhóm về cửa sổ bảo trì. Người dùng có thể phải đăng nhập lại.

### 1.3 Các bước thực hiện

Thứ tự bắt buộc: **migration DB → backend → smoke backend → frontend → smoke trên trình duyệt**.

1. **Tạm tắt auto-deploy** trên Render và Vercel, để việc merge không kích hoạt hai bên deploy lệch nhau.
2. **Đặt env trên Render** (backend):
   - `FRONTEND_URL`: origin frontend production, ví dụ `https://<app>.vercel.app`.
   - `CORS_ALLOWED_ORIGINS`: đúng origin frontend, không có path, không có dấu `/` ở cuối.
   - `PUBLIC_API_URL`: origin HTTPS của backend, dùng để sinh URL ảnh upload.
   - Kiểm tra `JWT_SECRET_KEY` đã có (dài ít nhất 32 ký tự). **Không đổi giá trị này**, nếu không mọi token hiện có sẽ mất hiệu lực.
3. **Đặt env trên Vercel** (frontend):
   - `NEXT_PUBLIC_API_URL`: origin backend, **không** thêm `/api/v1`.
4. **Chạy migration DB** (xem mục 1.5). Phải xong **trước** bước 6:
   - Nếu DB production chưa bao giờ được Alembic quản lý (tạo bằng script SQL cũ), từ một máy tin cậy chạy `python -m scripts.migrate verify`, rồi `python -m scripts.migrate adopt`, trước khi chạy `upgrade`. Workflow trên GitHub chưa hỗ trợ `verify`/`adopt`.
   - Chạy workflow **Database migrations** với `environment=production`, `revision=head`, `allow_contract=false`. Lần này workflow sẽ áp dụng `20261122_03_media`. Giữ log run làm bằng chứng.
   - Xác nhận `python -m scripts.migrate status` trên DB đích trả `20261122_03 (head)`.
5. **Chọn commit deploy:** `develop` hiện tại (đã gồm PR #12 và PR #14).
6. **Deploy backend** trên Render. Chờ `/health` xanh. Bản free bị "ngủ" khi không dùng, nên request đầu tiên có thể mất khoảng một phút.
7. **Smoke backend** (chỉ đọc). Chạy từ thư mục `backend`:

   ```powershell
   # Lấy access token của tài khoản test từ password manager; không dán vào lệnh để tránh lưu vào history.
   $env:SMOKE_ACCESS_TOKEN = Read-Host 'Access token'
   .venv\Scripts\python.exe -m scripts.deployment_smoke --origin https://<backend-origin>
   Remove-Item Env:SMOKE_ACCESS_TOKEN
   ```

   Script kiểm tra health, `auth/me`, `users/me`, `tags` và `feed`, và không đi theo redirect. Thêm một bước tay: `GET https://<backend-origin>/openapi.json` phải có 62 operation.
8. **Deploy frontend** trên Vercel: redeploy **không dùng build cache**, để bundle nhận `NEXT_PUBLIC_API_URL` mới.
9. **Smoke trên trình duyệt**, theo luồng mục E của checklist: login → hoàn thành profile → feed và lọc tag → tạo bài (bài của user thường sẽ ở trạng thái pending) → admin duyệt → xem chi tiết, comment, like, bookmark → thông báo → logout. Mở DevTools, xác nhận:
   - mọi request đi tới `/api/v1/...`;
   - không có lỗi CORS;
   - không có lỗi mixed content.
10. **Bật lại auto-deploy** và theo dõi log. Mỗi response có header `X-Request-ID` để tra log.

### 1.4 Rollback

Migration `20261122_03_media` chỉ **mở rộng** schema (bảng mới, cột nullable, index), nên app cũ vẫn chạy được trên schema mới. Rollback quay app về bản cũ, **giữ nguyên schema**:

1. Redeploy **cả hai** bản cũ: backend trên Render, frontend trên Vercel (dùng deployment ID đã ghi ở mục 1.2). Không rollback chỉ một bên.
2. Nếu đã đổi env (`CORS_ALLOWED_ORIGINS`, `NEXT_PUBLIC_API_URL`) thì trả về giá trị cũ. Frontend cũ phải dùng **đúng build cũ**, không build lại với env mới.
3. Chạy lại smoke (health, login, feed) trên bản cũ.
4. **Không chạy `alembic downgrade`.** Downgrade của `20261122_03_media` xóa bảng `media` và cột `posts.cover_media_id` (mất dữ liệu), nên script đòi opt-in `contract`. Chỉ làm khi nhóm đã quyết định có kế hoạch recovery riêng.

Điều kiện dừng và rollback: smoke backend fail, frontend có lỗi CORS hoặc 404 hàng loạt, hoặc login không hoạt động.

**Nếu migration fail** (bước 4): dừng, **không deploy backend mới**, vì backend mới cần cột `posts.cover_media_id`; thiếu cột thì mọi truy vấn bài viết trả 500. App cũ vẫn chạy bình thường. Kiểm tra revision và catalog thực tế (`scripts.migrate status`, `scripts.migrate inventory`) trước khi thử lại. Không `stamp` để bỏ qua lỗi.

### 1.5 Migration `20261122_03_media`

| | |
|---|---|
| Nguồn | PR #14 (MD-01 #5), tác giả Đông; Bình review và deploy |
| Phase | `expand`; nối tiếp `20261119_02` |
| Thay đổi | Tạo bảng `media` (CHECK status/purpose/size, 3 index, unique filtered `final_key`); thêm `posts.cover_media_id` nullable, FK `fk_posts_cover_media` tới `media.id`, unique filtered index `uq_posts_cover_media` |
| Dữ liệu cũ | Không backfill, không sửa hàng nào có sẵn |
| App cũ trên schema mới | Chạy được (cột mới nullable, app cũ không đọc tới) |
| App mới trên schema cũ | **Không chạy được**: `SELECT posts` có `cover_media_id` → 500 |
| Downgrade | Phá hủy dữ liệu, cần opt-in `contract`; không dùng cho rollback thường |
| Đã kiểm chứng | CI `Verify versioned SQL Server migrations` pass trên `0bfedd6` (SQL Server 2022, DB tạm). Chưa chạy trên Azure SQL thật |

Trên Azure SQL, thời gian chạy phụ thuộc kích thước bảng `posts` (thêm cột nullable và tạo filtered index). Với dữ liệu đồ án, dự kiến chỉ vài giây; vẫn nên chạy trong cửa sổ bảo trì.

---

## 2. Việc 2: Checklist triển khai (mục 21)

Mục 21 có 25 mục: 1 Passed, 23 Pending, 1 N/A. "Pending" nghĩa là **chưa kiểm tra**, không có nghĩa là đã fail. Một mục chỉ được đánh Passed khi có bằng chứng thật: link run CI, output lệnh, ảnh chụp, hoặc deployment ID.

### 2.1 Cách cập nhật trạng thái

Mục 21 được sinh từ script, nên **không sửa tay** `docs/API_CONTRACT.md`:

1. Sửa tuple tương ứng trong `render_deployment_checklist` của [render_api_contract.py](../../backend/scripts/render_api_contract.py): cột Status và cột Evidence.
2. Từ thư mục `backend`, chạy `python -m scripts.render_api_contract`, sau đó `python -m scripts.check_api_contract --check-docs`.
3. Commit cả script lẫn tài liệu trong cùng một PR.

### 2.2 Quyết định cần chốt trước

| Quyết định | Phương án | Đề xuất |
|---|---|---|
| **Có môi trường staging không?** | (a) Thêm một Render service, một Vercel preview và một DB Azure SQL riêng. (b) Không có staging: dùng Docker Compose local làm môi trường thử, đánh các mục staging là **N/A có lý do** | Đồ án dùng plan free: chọn (b). Ghi lý do vào Notes. |
| **Migration chạy ở đâu?** | (a) Workflow GitHub `database-migrations.yml` chạy tay trước mỗi lần deploy. (b) `preDeployCommand: python -m scripts.migrate upgrade head` trong `render.yaml` | Chọn (a). Theo tài liệu Render, pre-deploy command chỉ có ở instance trả phí (cần kiểm tra lại); workflow cũng đã có sẵn. |
| **Outbox worker chạy ở đâu?** | (a) Render Background Worker (trả phí). (b) Cron hoặc GitHub Actions định kỳ gọi `python -m scripts.outbox_worker --once`. (c) Tạm chấp nhận không gửi email trên production | Phối hợp với Thiện (AU-01 #6) và INF-01 #2. Tới khi chốt, ghi rõ: forgot-password trên production chưa gửi được email. |

### 2.3 Hướng dẫn theo nhóm

**A — Origin, CORS, HTTPS** (Bình + Na)
- Local: chạy `docker compose up`, mở trình duyệt tại `http://localhost:3000`, kiểm tra request tới `http://localhost:8000/api/v1/...`.
- Production: dùng DevTools ở bước 9 của mục 1.3. Thêm kiểm tra preflight CORS:
  `curl -i -X OPTIONS https://<backend>/api/v1/feed -H "Origin: https://<frontend>" -H "Access-Control-Request-Method: GET"`.
  Kết quả phải có `access-control-allow-origin` đúng origin frontend.
- Đặc biệt kiểm tra URL ảnh trả về từ upload: phải là `https://` (đúng `PUBLIC_API_URL`), không phải `http://`.
- Bằng chứng: ảnh chụp tab Network, hoặc output curl (che token).

**B — Auth** (Thiện + Na)
- Làm trên trình duyệt bằng tài khoản test:
  - đăng ký → hoàn thành profile;
  - sai mật khẩu → hiện lỗi;
  - để access token hết hạn → refresh tự động (để thử nhanh, có thể tạm đặt `ACCESS_TOKEN_EXPIRE_MINUTES=1` trên môi trường thử, **không** đặt trên production);
  - logout → localStorage được xóa;
  - tài khoản bị ban → nhận 403.
- Google OAuth giữ **N/A** (Deferred, AU-03).

**C — Thứ tự rollout** (Bình + Na + maintainer domain)
- Làm theo mục 1.3. Các mục C chuyển Passed khi đã cutover thành công theo đúng thứ tự và có log của từng bước.

**D — Migration** (Bình + maintainer domain)
- Single runner: workflow có `concurrency` theo từng environment, và Render không chạy migration lúc startup. Bằng chứng là link run của workflow.
- Revision: output `scripts.migrate status` trên DB đích phải là `20261122_03 (head)`.
- Expand/contract: `20261122_03_media` là expand-only, không backfill. Bằng chứng: log run workflow, output `status` trước/sau, và kết quả smoke sau deploy.
- Xử lý migration lỗi: theo mục 1.4 (phần "Nếu migration fail"). Đánh Passed khi đã kiểm tra được trên DB thử (Docker Compose local hoặc staging) rằng quy trình dừng đúng.

**E — Smoke** (Bình, Thiện, Na, Đông, Chiều, Duy)
- Health và DB: `deployment_smoke` (đã có `tags` và `feed` là các truy vấn cần DB).
- Auth/current user: cũng nằm trong `deployment_smoke`.
- Create post/feed/interactions và browser E2E: thực hiện bước 9 của mục 1.3. Dữ liệu test (bài, comment, report) dùng tài khoản test và dọn sau khi xong.

**F — Rollback** (Bình + Na)
- Trước cutover: ghi deployment ID cũ (mục 1.2).
- Diễn tập một lần: redeploy bản cũ trên Vercel preview, hoặc dùng "Rollback" của Render trên một service thử, rồi chạy lại smoke. Chỉ đánh Passed khi đã thực sự diễn tập.
- Schema rollback safety: diễn tập chạy **app cũ trên schema đã có `20261122_03`** (Docker Compose local: `upgrade head`, rồi chạy image backend cũ, smoke). Đánh Passed khi app cũ chạy được mà không cần downgrade.

### 2.4 Thứ tự ưu tiên

1. Tạo GitHub Environments và secret, chốt ba quyết định ở mục 2.2.
2. A local, B, E local, D revision: làm được ngay, không cần cutover.
3. Cutover theo mục 1 để xử lý A production, C và E production.
4. F: diễn tập rollback.
5. Cập nhật mục 21 bằng renderer, rồi cập nhật `PROJECT_STATUS.md` khi chốt đợt.

---

## 3. Rủi ro còn mở

- **Email production:** không có Outbox worker và chưa có `RESEND_API_KEY` trên Render. Forgot-password trả 202 nhưng email không được gửi.
- **Ảnh upload mất** sau mỗi lần deploy trên Render free. R2 mới có primitives (PR #14), chưa nối vào HTTP; chỉ hết khi MD-01 #5 tích hợp router và cấu hình env R2 trên Render.
- **Migration trên Azure SQL chưa chạy thật:** CI chỉ kiểm tra trên SQL Server 2022 container. Phải có backup trước khi chạy.
- **Cold start trên Render free** có thể làm request đầu tiên của frontend bị timeout. Đây không phải lỗi API.
