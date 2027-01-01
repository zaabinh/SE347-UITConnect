# UITConnect V2 — Testing & Quality Gates

> Snapshot: 2026-12-07, `develop` at `12fafeaccdf74ca82111d201dc7acc4eb19ee5be`. This document defines verification procedures and proposed release gates; it is not a report that tests have passed. Branch-specific commands and toolchains must be checked before running.

Sources: [CI workflow](../.github/workflows/ci.yml), [migration workflow](../.github/workflows/database-migrations.yml), [README](../README.md), [Alembic runbook](../backend/alembic/README.md), [transactions](BACKEND_TRANSACTIONS.md). Current evidence belongs in [PROJECT_STATUS.md](PROJECT_STATUS.md) or PR descriptions; no duplicate test-status log here.

## 1. Test strategy

| Level | Purpose | Current mechanism / target |
| --- | --- | --- |
| Unit / domain | Business rules, input validation, ranking, state transitions | Backend pytest; frontend pure logic tests where present on feature branch |
| Application / transaction | Use-case atomicity, permissions, failure recovery | Existing backend transaction tests, often disposable SQLite DB |
| SQL Server integration | SQL dialect, constraints, DDL, lock behavior, Alembic | `scripts.verify_migrations` in isolated SQL Server; feature-specific DB tests required |
| API contract | Routes, DTOs, statuses, auth, consumers, breaking changes | `tests/api_routes.json` baseline; additional v1 compatibility tests on API-01 branch |
| Frontend build / regression | TS/JS integration, lint, production build, UI behavior | CI lint/build; browser smoke checklist; automated E2E expansion proposed, not installed on develop |
| End-to-end / staging | Actual API + DB + frontend + authorized providers | Manual/scripted smoke for core flows; R2/Resend integration and performance evidence pending |

Do not substitute SQLite for SQL Server when behavior depends on `UNIQUEIDENTIFIER`, filtered indexes, locking, collation, migration DDL or dialect-specific queries. A passing mock is not proof that a live provider is configured or usable.

## 2. Reproduce the baseline locally

Use Python 3.12 and Node.js 20 as pinned in current CI; inspect branch dependencies first. Run from the repo root unless specified.

```bash
# Validate Compose without printing secrets.
docker compose config --quiet
# Start disposable/local development stack (not shared production data).
docker compose up -d --build
```

Local frontend: `http://localhost:3000`; backend docs: `http://localhost:8000/docs`; health: `http://localhost:8000/health`. Configure local env using the existing examples, never real production secrets. Compose initializes local DB via the dedicated setup command; backend does not create schema on startup.

Backend from `backend/`, in an isolated virtual environment:

```bash
pip install -e '.[dev]'
python -m scripts.install_oasdiff
python -m pytest -q
```

Run a targeted test before full suite, e.g. `python -m pytest -q tests/test_auth_transactions.py`. Select files on the checked-out branch. Do not commit local env, caches or ad hoc helper scripts.

Frontend from `frontend/`:

```bash
npm ci
npm run lint
npm run build
```

These are configured CI commands. `npm run build` checks production compilation; optionally run `npx --no-install tsc --noEmit` when the installed toolchain supports it. `develop` does not declare a general `npm test` script; do not assume one exists or install new test dependencies merely for a status check. If lint/build fails, report actual error and distinguish pre-existing failures from regressions.

### Kiểm thử hồi quy và benchmark cho Feed

Sau khi cài các dependency dùng trong CI, chạy các lệnh sau từ thư mục `backend/`.

```sh
python -m pytest -q tests/test_content_v1.py tests/test_feed_upload_api.py
python -m pytest -q -s tests/test_hybrid_feed.py
python -m pytest -q -s tests/benchmark_feed.py
```

Trong thư mục `frontend/`, chạy `npm run test:contract` để kiểm tra việc chuyển trang, thử lại yêu cầu (retry), bỏ qua phản hồi từ yêu cầu đã lỗi thời (stale requests) và tải lại danh sách sau khi thích bài. Xem [kết quả benchmark Feed](FEED_BENCHMARK.md) để hiểu phạm vi truy xuất, giới hạn của snapshot và cách diễn giải các chỉ số đánh giá offline.

### Semantic Search Việt–Anh

CoreAPI giữ quyền xem, lọc tag, xếp hạng và phân trang. Chỉ nhánh For You với
`sort=latest` và truy vấn dài 1–1.024 ký tự sau khi trim dùng tìm kiếm mới.
Các chế độ khác, truy vấn rỗng hoặc quá dài và trường hợp tắt `SEMANTIC_SEARCH_ENABLED`
đi theo luồng cũ. Frontend dùng API v1 hiện có.

**Chạy local bằng PowerShell** từ thư mục gốc với DB thử nghiệm. Chuẩn bị model đã
xác minh theo [README AI Service](../../ai-service/README.md), tạo `ai-service/.env`
với `AI_SERVICE_TOKEN` ngẫu nhiên tối thiểu 32 ký tự ASCII, không khoảng trắng.
Đảm bảo biến cùng tên trong shell không ghi đè token của Compose. Không in cấu hình
chứa secret. Giữ batch mặc định 8 và dùng một tiến trình lập chỉ mục.

```powershell
$dc = @('compose','--env-file','ai-service/.env','-f','docker-compose.yml','-f','docker-compose.ai.yml','--profile','ai')
$env:AI_SERVICE_ENABLED = 'true'
$env:EMBEDDING_PRECOMPUTE_ENABLED = 'true'
$env:SEMANTIC_SEARCH_ENABLED = 'true'
docker @dc config --quiet
docker @dc up -d --build ai-service backend
docker @dc ps
docker @dc exec backend python -m scripts.migrate status
docker @dc exec backend python -m scripts.index_embeddings
```

Kiểm tra DB đã áp dụng `20261222_04` trước lệnh cuối. Thêm `--interval 60` để quét
định kỳ. Tác vụ đọc từng trang 32 bài theo ID, so sánh hash tiêu đề/nội dung và
revision, chỉ encode phần thay đổi rồi kiểm tra lại trước khi ghi. Mỗi bài dùng tối đa
8 đoạn 256 ký tự, ưu tiên đầu và cuối nếu quá dài. Đoạn vượt giới hạn token được
chia nhỏ có giới hạn. Bài bị ẩn, kể cả share có bản gốc bị ẩn, được dọn ở lần quét sau.
Tác vụ riêng tránh đưa event mới vào Outbox đang xử lý email. Chi phí đọc mỗi vòng
tăng theo tổng số bài. Khi AI lỗi, lần quét tiếp theo tiếp tục bỏ qua các bài đã cập nhật.
Khi đổi model, đồng bộ revision hai bên và chạy lại tác vụ. Nếu đổi cách chia đoạn,
tăng phiên bản trong `Document.digest`.

**Kiểm tra chức năng**

1. Tạo bài tiếng Anh và tiếng Việt, chạy index rồi thử truy vấn khác ngôn ngữ, không dấu và lọc tag.
2. Sửa hoặc ẩn bài giữa hai trang. CoreAPI phải bỏ qua bản cũ dù chưa quét lại.
3. Chạy `docker @dc stop ai-service`, tìm lại từ khóa khớp trực tiếp ở trang 1.
   Feed phải trả kết quả lexical. Khởi động lại bằng `docker @dc start ai-service`.
4. Đặt cả ba biến trên về `'false'`, chạy `docker @dc up -d --no-deps backend` và kiểm tra Feed cũ.

Khi bật tìm kiếm, CoreAPI lấy hợp của 200 bài gần nhất và 200 bài khớp lexical gần nhất.
Lexical ưu tiên tiêu đề trùng hoàn toàn, tiếp theo là chứa từ khóa ở tiêu đề rồi nội dung.
SQL Server dùng CHARINDEX với collation CI_AI và xử lý Đ/đ. Phép dò có thể quét nhiều dòng.
**Bài cũ ngoài cả hai nhóm sẽ không được tìm thấy bằng ngữ nghĩa**, dù đã lập chỉ mục.
Ba giới hạn tương ứng là `SEMANTIC_RECENT_LIMIT`, `SEMANTIC_LEXICAL_LIMIT` và `SEMANTIC_RESULT_LIMIT`.

CoreAPI giải phóng transaction đọc trước khi gửi truy vấn tới AI. Điểm semantic
là cosine lớn nhất trong các đoạn hợp lệ. RRF cộng `1 / (k + rank)` từ hai danh sách,
ưu tiên lexical khi bằng điểm. Snapshot lưu tối đa 200 kết quả theo mặc định.
`total` là số ID trong snapshot. Trang 1 tạo lại thứ tự, các trang sau dùng cache
trong cùng process tối đa 120 giây. Hết hạn, bị đẩy khỏi cache hoặc đổi worker có thể
làm thay đổi thứ tự. Kiểm tra lại quyền và hash có thể làm trang ngắn hơn.

Khi thiếu index, tắt client, lỗi mạng, HTTP lỗi hoặc vector sai, CoreAPI dùng lexical.
Mặc định timeout kết nối 200 ms, tổng 1.000 ms. Sau 3 lỗi liên tiếp, client ngừng gọi
30 giây rồi cho một request thử lại. Không giữ kết nối DB trong lúc chờ AI.
Staging/production yêu cầu HTTPS, giữ nguyên APP_ENV. Bình phụ trách migration, smoke
và duyệt bật từng flag. Không bật mặc định khi deploy.

**Benchmark local** dùng `python -m pytest -q -s tests/benchmark_semantic_search.py`
từ `backend` trong môi trường test có pytest, kết nối mạng riêng với AI Service đã warmup,
cùng token và `AI_SERVICE_URL=http://ai-service:8080`. Đặt `AI_EMBEDDING_REQUESTS_PER_MINUTE=600`
cho container benchmark riêng. Test thường chạy bằng `python -m pytest -q tests/test_semantic_search.py`
và không cần model.

Docker Python 3.12, MiniLM INT8 thật, SQLite và TestClient, 46 bài tổng hợp.
Quét ngưỡng 0,35–0,50 bước 0,01 và mốc cũ 0,474. Trên 51 bài trong scripts/data.json,
tập TUNE gồm 6 truy vấn IT và 6 truy vấn âm. Nếu chỉ đổi ngưỡng, 5/6 truy vấn tìm đúng
chủ đề trong top 5 ở mọi mức. Cộng 0,15 vào cosine khi cả truy vấn và cụm từ nguyên vẹn
trong bài cùng nhóm thuật ngữ Việt–Anh cho 6/6 ở 0,35–0,46 và 5/6 ở 0,47–0,50.
Cả hai cách đều có 0/6 dương giả trên TUNE. Chọn mức cao nhất đạt 6/6 là
`SEMANTIC_THRESHOLD=0.46`, giữ `SEMANTIC_RRF_K=60`. Cập nhật biến môi trường nếu đang
ghi đè ngưỡng cũ. Không thay đổi digest, dữ liệu embed hay luồng lexical khi AI tắt.

**Đánh giá riêng trên seed** với 7 truy vấn dương và 5 âm. Hit@5 tính một lần đúng
khi có ít nhất một bài đúng chủ đề trong top 5. FPR là tỷ lệ truy vấn âm có kết quả.

| Cách xếp hạng | Hit@5 | FPR |
| --- | ---: | ---: |
| 0,474 cũ | 0/7 | 0/5 |
| Chỉ hạ xuống 0,46 | 1/7 | 0/5 |
| 0,46 và cộng điểm thuật ngữ | 7/7 | 0/5 |

“cơ sở dữ liệu” trả Review SQL Server cho người mới, “làm việc nhóm” trả Kinh nghiệm
làm đồ án nhóm đông người. “piano lessons” và “công thức làm bánh mì” đều rỗng.
Các ví dụ trong issue đã được biết khi thiết kế từ điển, nên cần thử thêm với truy vấn
mới. Điểm cộng chỉ áp dụng cho nhóm đã khai báo và không mở rộng candidate pool.

Trên bộ cũ (mỗi truy vấn dương có một bài chuẩn), Hybrid trước và sau đều đạt
Recall@5 0,825 và FPR 0/5. Bảy truy vấn dương vẫn trượt, gồm 3 synonym, 2 Việt→Việt
và 2 Anh→Anh. Cụ thể là “nơi ở cho sinh viên”, “mất mật khẩu”, “reduce page load time”,
“how do I prevent memory leaks”, “tìm đồng đội”, “job openings” và “fix bugs”.
Kết quả sau thay đổi trên bộ cũ:

| Phương pháp | Precision@5 | Recall@5 | NDCG@5 | MRR@5 | Dương giả |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lexical | 0,070 | 0,350 | 0,3500 | 0,3500 | 0/5 |
| Semantic | 0,135 | 0,675 | 0,6289 | 0,6125 | 0/5 |
| Hybrid | 0,165 | 0,825 | 0,7789 | 0,7625 | 0/5 |

Tập đánh giá có 40 truy vấn dương, mỗi truy vấn gán một bài đúng nên Precision@5 tối đa
0,20. Hybrid đạt 5/5 ở từng nhóm Việt→Anh, Anh→Việt, mixed, không dấu và exact,
3/5 ở từng nhóm Việt→Việt và Anh→Anh, 2/5 với từ đồng nghĩa. Năm truy vấn âm chưa đủ
để kết luận tỷ lệ dương giả trong thực tế.

Một lượt lập chỉ mục mất 0,675 giây. Trên 57 request tuần tự gồm cả tập hiệu chỉnh,
p50/p95 của Feed là 24,49/38,89 ms. Số liệu này chỉ mô tả bộ thử nhỏ với service đã nạp model.
SQL Server 2022 được thử riêng với vector giả cho migration, lưu/đọc và tìm bài cũ không dấu.
Chưa đo tải đồng thời, cold start toàn hệ thống hay staging trên Render.

### Gợi ý tag cho bản nháp (TG-01, #9, #50)

Xem [API contract](../API_CONTRACT.md) cho request, response và quyền truy cập.
Bật `AI_SERVICE_ENABLED=true` và `SEMANTIC_TAG_SUGGESTIONS_ENABLED=true` trên CoreAPI
local để dùng MiniLM. Flag thứ hai mặc định tắt. Khi tắt, khi hết quota, timeout
hoặc gặp lỗi AI, endpoint vẫn xếp hạng bằng từ khóa, sở thích và độ phổ biến.
Không cần migration hay lập chỉ mục bài viết để gợi ý tag.

- Từ khóa nguyên cụm được 4 điểm ở tiêu đề, 2 điểm ở nội dung. MiniLM đóng góp
  0,50 × cosine lớn nhất ở tiêu đề + 0,35 × cosine lớn nhất ở nội dung, chặn dưới tại 0.
  Khi AI thành công, giữ tag khớp từ khóa hoặc có điểm semantic từ 0,32 trước khi
  cộng điểm thưởng. `limit` là số tối đa, kết quả có thể rỗng. Không thêm tag chỉ
  vì phổ biến hoặc hợp sở thích để đủ số lượng.
  Sở thích cộng 0,015 và độ phổ biến góp dưới 0,01. Bằng điểm thì xét tên rồi ID.
- Mỗi worker giữ vector cho tối đa 256 tag phổ biến. Khóa gồm revision, ID, tên và slug.
  Đọc lại catalog khi có request và kiểm tra lần nữa sau inference. Những tag còn lại
  vẫn được xét khi khớp từ khóa. Mỗi lượt nạp tối đa 32 tag, 8 đoạn mỗi batch.
  Diễn giải nhãn ngắn như cp, doan cho MiniLM, giữ nguyên tên tag trả về từ DB.
- Mỗi đoạn nháp tối đa 96 ký tự, tối đa 3 đoạn tiêu đề và 5 đoạn nội dung (đầu và cuối).
  AI Service vẫn kiểm tra 128 token và có thể từ chối đoạn nhiều token. Khi đó dùng fallback.
  Thời gian chờ AI tối đa 550 ms. Mỗi worker chỉ xử lý một lượt AI gợi ý tag đồng thời,
  tối đa 30 lần gọi embedding/phút gồm cả cache miss. Cooldown độc lập với Search.
  Quota toàn dịch vụ và slot inference vẫn dùng chung, cần kiểm tra tải khi chạy nhiều worker.

Từ `backend`, chạy `python -m pytest -q tests/test_tag_suggestions.py` cho regression.
Chạy `python -m pytest -q -s tests/benchmark_tag_suggestions.py` với AI Service local
như benchmark Search, đặt `AI_EMBEDDING_REQUESTS_PER_MINUTE=600` chỉ ở container test.
Pilot và holdout mỗi tập có 30 bản nháp gán nhãn tay (10 Việt, 10 Anh, 10 mixed),
25 tag seed, không có sở thích hoặc tag đã chọn. Baseline từ khóa mô phỏng frontend
với trọng số 4/2. Recall@5 là trung bình tỷ lệ tag chuẩn trong 5 gợi ý đầu mỗi bài.
Tập ngoài chủ đề gồm hai ví dụ review (làm bánh mì, mất thẻ sinh viên ở nhà xe)
và sáu ví dụ tự bổ sung. Vì không có tag đúng, tập này đo số tag sai trung bình mỗi bài.
Benchmark dùng lại cùng điểm MiniLM cho từng ngưỡng và báo lỗi nếu AI fallback.

| Ngưỡng semantic | Recall@5 pilot | Recall@5 holdout | Tag sai/bài ngoài chủ đề |
| --- | ---: | ---: | ---: |
| Không lọc | 0,811 | 0,867 | 5,0 |
| 0,30 | 0,811 | 0,800 | 0 |
| 0,32 | 0,811 | 0,800 | 0 |
| 0,35 | 0,778 | 0,700 | 0 |

Chọn 0,32 vì đây là ngưỡng cao nhất đã thử vẫn giữ Recall@5 pilot.
So với khi không lọc, holdout giảm 6,7 điểm phần trăm (Việt 0,80, Anh 0,90,
mixed 0,70 sau lọc). Cả 8 bài ngoài chủ đề đều trả danh sách rỗng ở 0,32.
Tập này nhỏ và khác tập của reviewer, chưa thể suy rộng ra dữ liệu thật.

| Tập | Từ khóa | Hybrid tại 0,32 | p50 | p95 |
| --- | ---: | ---: | ---: | ---: |
| Pilot | 0,378 | 0,811 | 21,22 ms | 24,54 ms |
| Holdout | 0,433 | 0,800 | 21,01 ms | 23,48 ms |

Đo local bằng Docker, SQLite, TestClient, MiniLM thật, user giả lập, request tuần tự
sau warmup với cache tag đã nạp. Trước khi bật production, cần xử lý giới hạn tải
và đo lại p95 trên staging (mục tiêu dưới 700 ms) với auth thật, Search và indexer.
Trong thử nghiệm của reviewer, 10/15 request fallback khi chạy 3 đợt, mỗi đợt 5
request đồng thời. Với 25 tag và cache trống, 4 lần gọi nạp tag để lại tối đa
26 lần gọi cho bản nháp trong phút đầu trên mỗi worker.

Frontend do Na tích hợp sau khi merge.

## 3. Existing CI and database verification

CI của backend chạy `python -m coverage run -m pytest -q` và `python -m coverage xml`. Workflow ánh xạ đường dẫn mã nguồn trong XML tới `backend/app` tính từ thư mục gốc của repository, sau đó tải báo cáo lên dưới dạng artifact `backend-coverage`. Báo cáo này chỉ đo coverage của Python. Các contract test của frontend chưa xuất báo cáo LCOV.

Để chuyển SonarCloud sang phân tích qua CI, người quản lý dự án cần cấu hình repository secret `SONAR_TOKEN`, tắt Automatic Analysis trên SonarCloud và đặt biến GitHub Actions `SONAR_CI_ENABLED=true` trong cùng đợt cấu hình.

Workflow quét các PR có nhánh nguồn trong cùng repository và các lần push lên `develop`. Việc tải artifact lên GitHub Actions chưa đủ để SonarCloud hiển thị coverage. Hãy kiểm tra log của scanner để xác nhận SonarCloud đã đọc báo cáo Python, sau đó kiểm tra coverage trên các file đã thay đổi.

CI của backend cài các dependency trong `backend/requirements-ci.txt` với tùy chọn `--only-binary :all: --require-hashes`. Lock file dành cho Python 3.12 trên Linux này bao gồm cả dependency dùng khi chạy ứng dụng và khi kiểm thử. Các module chạy trực tiếp từ mã nguồn backend đã checkout.

Khi cần cập nhật lock file, chạy `uv pip compile pyproject.toml --extra dev --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --generate-hashes --no-header --no-annotate --quiet -o requirements-ci.txt` từ thư mục `backend/`, rà soát các thay đổi phiên bản rồi chạy CI. Image backend cài từ `requirements.txt`, lock file chỉ gồm dependency khi chạy ứng dụng. Sau mỗi lần cập nhật `requirements-ci.txt`, tạo lại file này cùng phiên bản bằng `uv pip compile pyproject.toml -c requirements-ci.txt --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --generate-hashes --only-binary :all: --no-header --no-annotate --quiet -o requirements.txt`. Máy local vẫn cài bằng `pip install -e '.[dev]'`. CI của frontend chạy `npm ci --ignore-scripts`, kiểm tra bảo mật dependency, chạy `npm run typecheck`, lint, contract test và build.

`python -m scripts.check_api_contract --export <path>` creates a new `.json` file inside the repository or system/runner temporary directory. Existing files are rejected; choose a fresh output path for repeated exports. This limits accidental overwrites and traversal through CLI arguments.

GitHub Actions `ci.yml` runs on pushes and PRs: backend dependency install/pytest, Docker image build, SQL Server migration verification in a disposable database, default-entrypoint container health smoke; frontend npm ci/lint/build. The health smoke uses SQLite and does not establish real SQL Server/provider connectivity. Verify actual workflow results for the PR/commit rather than claiming success from the YAML.

Database commands (from `backend/`):

```bash
python -m scripts.migrate status
python -m alembic check
python -m scripts.verify_migrations
```

Use a permitted test SQL Server environment for `verify_migrations`, which creates/removes a disposable verification database per runbook. Do not point it at production without explicit approval; do not run destructive commands or force stamp. For a local disposable application database, `python -m scripts.setup_local_db --wait 90` prepares schema. For shared environments, Bình runs reviewed migrations via the manual workflow **before deploying code requiring the schema**. Schema revisions and backfills need SQL Server evidence; destructive contract requires approved opt-in and verified compatibility. Read the runbook for exact commands/guards.

API v1 tests on `refactor/api-standard`: `tests/test_api_contract.py`, `tests/test_api_compatibility.py`, `tests/test_api_security_v1.py`, `tests/test_frontend_api_inventory.py` and related fixtures. These are branch-specific, not merged baseline. Reuse them when integrating; don't create duplicate one-off comparison scripts. Generated OpenAPI and approved human-readable contract must agree; test old/new consumers where cutover is required.

## 4. Regression matrix by domain

| Area | Required cases before acceptance |
| --- | --- |
| Auth / onboarding | Duplicate register, valid/expired/used verify token, resend cooldown, reset token replay/expiry, password policy server/FE consistency, refresh rotation/reuse/logout, banned users, OAuth callback safety, correct redirects and profile completion |
| Posts / comments | Create/edit/delete, ownership, nested replies, invalid parent, visibility, moderation transitions, rollback on partial failure, like/bookmark idempotency according to approved API |
| Share / moderation | Original active → restricted/deleted; cover and copied text cannot leak if policy forbids access; admin rights, report resolution and notification/audit atomicity |
| Feed / search | Stable ordering and tie-break, no duplicates/missing pages in fixed dataset, tag filters, Vietnamese/Unicode, empty input, visibility, query/index performance, cold start |
| Frontend / mock cleanup | Actual consumer paths, auth guards, loading/error/empty, no inert actions/fake success, supported controls retained, responsive create/edit/feed/profile/dashboard, refresh/back-forward URL state |
| Tag suggestions | Existing tags only, content relevance vs interests, stale/debounced requests, timeout and deterministic fallback, manual selection and moderation, cache invalidation, multilingual evaluation and CPU/RAM benchmark |
| Notifications / email | Correct recipient/event/channel, atomic in-app records, retry/idempotency, HTML/text render and safe escaping, no sensitive logs, prefs and essential security emails, reconnect/resync when realtime implemented |
| R2 media | Unauthorized intent/complete/read/delete, actual file validation, byte/pixel/frame limits, expired PUT, reuse cannot change verified final object, concurrent complete/lease loss, failed DB commit/orphan, visibility, GET refresh, cleanup and migration |
| AI (when approved) | Permission-aware retrieval, content provenance, prompt input limits, unavailable model, no draft/private data leakage, relevance/quality and latency/cost evaluation |

Not every feature exists on baseline. Tests for planned features are acceptance criteria, not current passes. Use only authorized test accounts and data. Run live Resend tests with controlled recipients, approved sender and safe secrets; do not send mail to arbitrary real users.

### Important current test sources

- `backend/tests/test_auth_transactions.py`, `test_auth_settings.py`, `test_config.py`.
- `test_posts_transactions.py`, `test_comments_transactions.py`, `test_users_transactions.py`, `test_moderation_transactions.py`, `test_notifications.py`, `test_report_service.py`, `test_report_schema.py`.
- `test_db_transactions.py`, `test_transaction_architecture.py`, `test_migrations.py`, `test_feed_upload_api.py`, `test_app.py`, `test_entrypoint.py`.
- On MD-01 branch: `test_media_primitives.py`, `test_media_migration.py`, existing `scripts/benchmark_media.py`; use actual branch revision and documented flags. Offline SDK/DDL/SQLite cases do not replace live R2/SQL Server smoke.
- On `NhatAnh` branch: smart-tag tests and implementation notes. The reported Node test uses `--experimental-strip-types`, which may require a newer Node version than baseline CI; verify compatibility before integrating instead of silently changing CI toolchain.

## 5. Staging smoke checklist (target gate)

Before running, Bình confirms staging DB, allowed origins, secrets, worker and private R2 bucket scopes; avoid exposing credentials in screenshots or logs. Test cases corresponding to not-yet-implemented features stay pending.

- [ ] Verify actual deployed commit, migration revision and API health; confirm FE calls correct API base/version.
- [ ] Register → verify → login → complete profile; test invalid/expired tokens, refresh, logout and rate limits once implemented.
- [ ] Upload real JPEG/PNG → complete → create post → approve; test invalid image, too-large content, unauthorized reads, signed URL expiry/refresh, update/remove cover and share visibility.
- [ ] Feed/search/tag discovery with pagination; create/comment/like/bookmark/follow/share; verify corresponding notifications for intended recipients.
- [ ] Review pending/rejected/deleted content as owner, ordinary user and admin; check no leakage via feed, share or media access.
- [ ] Verify email with approved test recipient and worker processing; distinguish provider acceptance from inbox delivery; simulate provider failure safely.
- [ ] Verify settings/preferences and realtime reconnect/resync if within release scope.
- [ ] Restart/redeploy to confirm persistent DB/R2 state and worker recovery; confirm no local-file dependency after storage cutover.
- [ ] Record commit, environment, tester, test data, expected/actual result, sanitized evidence and blockers in PR/issue.

## 6. Performance, reliability and security gates

Do not invent latency targets. Measure baseline on representative data and actual deployment tier, then agree budgets before claiming optimization. For R2 verification use the approved 8M-pixel starting cap (up to 4096 per dimension, 5 MiB compressed), concurrency/resource controls and benchmark before raising to 16M. Measure cold/warm p50/p95 latency, peak process memory, CPU, throughput and failures for near-limit image and concurrent cases; note instance plan, file type and input distribution. For semantic tag suggestion measure model load, warm latency, memory, concurrent requests, fallback behavior and relevance in Vietnamese/English. For feed/search inspect SQL Server execution plans and realistic cardinality, not just SQLite timings.

Security review includes authorization/IDOR, OAuth/token transport, password/reset lifecycle, rate limits, media upload abuse and capability expiry, CORS, secret redaction, SSRF-safe legacy migration, dependency audit and failed-event retention. Availability review includes stale leases, DB/provider downtime, retries, rollback, backups and recovery. Do not perform stress/security tests on shared production without explicit authorization.

## 7. PR acceptance and evidence template

Use the issue-specific DoD first. Minimum checks: scope/diff review, targeted tests, relevant full suites and CI, API/consumer compatibility, SQL Server migration test when schema changes, manual staging proof for live-provider flows. Report skipped tests explicitly. Block merge for unresolved security/data correctness/contract regressions or required checks failing; distinguish minor style findings. Merge/deploy requires the lead's approval.

```text
Issue / PR:
Base and tested commit:
Environment (local / SQL Server test / staging):
Commands run and exact result:
DoD items verified / pending:
API, schema, env changes:
Manual smoke evidence:
Known failures, skipped checks, limitations:
Review decision / remaining blockers:
```

Historical results are recorded with their original source in PROJECT_STATUS; do not promote them to a new pass. No CI, benchmark, migration or live smoke was executed merely to author this document.
