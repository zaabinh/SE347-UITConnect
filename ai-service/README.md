# AI Service dùng chung của UITConnect

[PR #29](https://github.com/zaabinh/SE347-UITConnect/pull/29) triển khai embeddings theo [kiến trúc dùng chung](../docs/development/ARCHITECTURE.md) và phạm vi [#7](https://github.com/zaabinh/SE347-UITConnect/issues/7), [#9](https://github.com/zaabinh/SE347-UITConnect/issues/9), [#11](https://github.com/zaabinh/SE347-UITConnect/pull/11). PR 2.1 tách runtime của Embedding và Generation trong cùng ứng dụng FastAPI. `POST /internal/v1/draft` và `POST /internal/v1/moderation` chạy với provider giả hoặc Gemini. Discussion do Duy triển khai sau. API key của provider chỉ thuộc AI Service.

CoreAPI giữ quyền truy cập DB, xác thực người dùng, chọn dữ liệu được phép gửi, ranking, RRF, phân trang và kiểm tra lại quyền xem. AI Service chỉ xử lý các đoạn văn bản do CoreAPI gửi. Không cấp quyền truy cập DB, JWT người dùng hoặc quyền gọi trực tiếp từ frontend. API nội bộ độc lập với API v1.

## Chuẩn bị model

Dùng [paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42), license Apache-2.0. Khi phân phối image kèm model, giữ license và các thông báo bản quyền áp dụng. `artifacts.py` ghim revision và SHA-256 của `onnx/model_qint8_avx512_vnni.onnx` và `tokenizer.json`. Chương trình kiểm tra cả hai trước khi đưa vào sử dụng và kiểm tra lại lúc khởi động. Không có tải model trong request.

Chạy từ thư mục gốc với Python 3.12+, Docker và Compose v2.24+. Các lệnh dưới đây dùng PowerShell. Chọn **một** cách cấp model.

```powershell
# Tận dụng bản đã có trên máy
Push-Location ai-service
python artifacts.py --source ../backend/.tmp/mini
Pop-Location
```

Nếu chưa có model, chạy `python artifacts.py` trong thư mục `ai-service/` để tải từ revision đã ghim.

## Chạy local

Tạo `ai-service/.env` từ `.env.example`. Lệnh sau sinh token ngẫu nhiên, chỉ ghi file mới và không in token. Khi đã có file, giữ nguyên secret đang dùng.

```powershell
python -c "from pathlib import Path; import secrets; p=Path('ai-service'); s=(p/'.env.example').read_text(); (p/'.env').open('x').write(s.replace('AI_SERVICE_TOKEN=', 'AI_SERVICE_TOKEN='+secrets.token_hex(32)))"
$dc = @('-f','docker-compose.yml','-f','docker-compose.ai.yml','--profile','ai')
docker compose @dc up -d --build ai-service
docker compose @dc ps ai-service
docker compose @dc exec -T ai-service python -c "from urllib.request import urlopen; print(urlopen('http://ai-private-api:8080/ready').read())"
docker compose @dc stop ai-service
```

Mặc định Compose chạy không có AI. Overlay tạo network nội bộ `ai_private` cho backend và AI Service. Không publish cổng AI ra host. Muốn thử cả stack, dùng `docker compose @dc up -d --build` với cấu hình DB local đã chuẩn bị. Backend không có `depends_on` tới AI. URL nội bộ dự kiến cho PR 3 là `http://ai-service:8080`. HTTP chỉ dành cho môi trường local cách ly.

Khi chạy trực tiếp, service chỉ lắng nghe trên `127.0.0.1` nếu `AI_BIND_HOST` trống hoặc chưa đặt. Compose dùng alias `ai-private-api` chỉ có trên mạng `ai_private` để bind Uvicorn và chạy healthcheck. CoreAPI vẫn gọi `http://ai-service:8080`. Benchmark luôn dùng loopback.

### Bật outbound khi cần gọi provider

Mặc định AI chỉ có mạng nội bộ. Khi cần kết nối ra ngoài, thêm overlay cuối cùng vào lệnh Compose. Chỉ `ai-service` tham gia `ai_egress`. Bridge này cho phép outbound Internet nói chung. Muốn giới hạn đích đến Gemini cần áp dụng thêm chính sách firewall hoặc proxy của môi trường triển khai.

```powershell
$provider = @('-f','docker-compose.yml','-f','docker-compose.ai.yml','-f','docker-compose.ai-egress.yml','--profile','ai')
docker compose @provider up -d --build ai-service
# Quay về cấu hình cách ly
docker compose @dc up -d --force-recreate ai-service
```

Bật outbound không tự bật Generation. Cần đặt cả `AI_GENERATION_ENABLED=true` và `AI_GENERATION_PROVIDER`. Provider `fake` không cần outbound.

## API nội bộ

- `GET /health` trả 200 khi tiến trình phục vụ HTTP, kể cả lúc model đang tải.
- `GET /ready` trả trạng thái từng capability. Sau warmup với cấu hình mặc định, kết quả là `{"embeddings":true,"generation":false,"disabled":["generation"],"status":"ready"}`. Probe này không gọi provider và không tiêu tốn quota.
- `POST /internal/v1/embeddings` yêu cầu `Content-Type: application/json` và `Authorization: Bearer <service-token>`. Token có ít nhất 32 ký tự ASCII, không chứa khoảng trắng. Service từ chối khởi động khi thiếu token.

Ví dụ một batch gồm hai đoạn đã được CoreAPI kiểm tra quyền truy cập.

```json
{
  "items": [
    {"id": "q1", "text": "điện toán đám mây"},
    {"id": "p1", "text": "Cloud computing"}
  ]
}
```

Kết quả 200 gồm `model`, `revision`, `dimension` bằng 384 và `items` theo đúng thứ tự gửi. Mỗi phần tử có `id` và `vector` gồm 384 số hữu hạn đã chuẩn hóa L2. Mô hình dùng mean pooling theo attention mask. CoreAPI cần kiểm tra toàn bộ các trường này trước khi dùng kết quả.

Giới hạn mỗi request là 32 KiB, từ 1 đến 8 đoạn, tối đa 1024 ký tự và 128 token tính cả special tokens mỗi đoạn. ID là chuỗi duy nhất trong batch, dài 1–64 ký tự thuộc `[A-Za-z0-9_.:-]`. Không cắt ngầm đoạn dài. CoreAPI cần chia đoạn trước khi gửi.

| HTTP | Ý nghĩa |
| --- | --- |
| 401 | Thiếu hoặc sai service token |
| 413 / 415 | Body quá lớn hoặc sai Content-Type |
| 422 | JSON, trường dữ liệu, ID, kích thước batch hoặc độ dài đoạn không hợp lệ |
| 429 | Hết slot inference hoặc vượt rate limit |
| 503 | Chưa sẵn sàng hoặc inference lỗi |
| 504 | Quá deadline. Phép tính native đang chạy vẫn giữ slot đến khi kết thúc |

### `POST /internal/v1/draft`

Dùng cùng `Content-Type` và service token như embeddings. Body tối đa 64 KiB.

```json
{
  "topic": "Kinh nghiệm học môn Công nghệ Web",
  "key_points": ["Làm đồ án sớm", "Học Git từ đầu"],
  "tone": "friendly",
  "language": "vi",
  "allowed_tags": ["web", "git"]
}
```

| Trường | Giới hạn |
| --- | --- |
| `topic` | Bắt buộc, 5–200 ký tự |
| `key_points` | Tối đa 8 ý, mỗi ý 1–300 ký tự |
| `tone` | `neutral` (mặc định), `friendly`, `academic` |
| `language` | `vi` (mặc định), `en` |
| `allowed_tags` | Tối đa 100 tag, mỗi tag 1–100 ký tự |

Kết quả 200 gồm `title` (5–255 ký tự), `content` (tối đa 3000 ký tự), `tags` (tối đa 5, chỉ lấy từ `allowed_tags`), `prompt_version`, `model` và `usage`. Service không lưu và không ghi log nội dung.

| HTTP | `detail` | Ý nghĩa |
| --- | --- | --- |
| 401 | `unauthorized` | Thiếu hoặc sai service token |
| 413 / 415 | `payload_too_large` / `json_required` | Body quá lớn hoặc sai Content-Type |
| 422 | `invalid_request` / `content_blocked` | Input sai hoặc provider từ chối nội dung |
| 429 | `busy` | Hết slot, vượt rate limit hoặc provider hết quota |
| 502 | `provider_error` / `invalid_output` | Provider lỗi hoặc trả sai cấu trúc |
| 503 | `not_ready` | Generation đang tắt hoặc chưa có provider |
| 504 | `deadline_exceeded` | Quá deadline |

Output của Gemini bị cắt vì hết token cũng trả `invalid_output`, không trả bản dở dang. Service không tự thử lại khi provider lỗi.

### `POST /internal/v1/moderation`

Nhận xét một bài chờ duyệt để admin tham khảo, không kết luận duyệt hay từ chối. Giới hạn body, xác thực và mã lỗi giống `/internal/v1/draft`.

```json
{
  "title": "Xin tài liệu ôn thi",
  "content": "Bạn nào có slide hay thì chia sẻ với.",
  "tags": ["database"],
  "language": "vi"
}
```

| Trường | Giới hạn |
| --- | --- |
| `title` | Bắt buộc, 1–255 ký tự |
| `content` | Tối đa 8000 ký tự, có thể trống |
| `tags` | Tối đa 20 tag, mỗi tag 1–100 ký tự |
| `language` | `vi` (mặc định), `en`, là ngôn ngữ của nhận xét |

Kết quả 200 gồm `summary` (tối đa 1000 ký tự), `flags` (tối đa 10), `prompt_version`, `model` và `usage`. Mỗi flag có `category` (`spam`, `harassment`, `hate_speech`, `violence`, `misinformation`, `other`), `quote` (có thể trống) và `explanation`. Service không kiểm tra `quote` có trong bài hay không, CoreAPI làm việc đó. Provider giả gắn nhãn `spam` khi `content` có đường dẫn.

Thử local với provider giả: đặt `AI_GENERATION_ENABLED=true` và `AI_GENERATION_PROVIDER=fake` trong `ai-service/.env`, sau đó chạy lại service. Kết quả có `model` bằng `fake` và chỉ là nội dung mẫu. Không dùng provider này ở staging hoặc production.

### Dùng Gemini

Tạo key tại [Google AI Studio](https://aistudio.google.com/apikey), sau đó đặt trong `ai-service/.env`:

```dotenv
AI_GENERATION_ENABLED=true
AI_GENERATION_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
```

- `GEMINI_MODEL` là tên model, không có tiền tố `models/`. Thiếu hoặc sai định dạng key hay model thì `generation` không sẵn sàng, embedding vẫn hoạt động.
- Cần thêm overlay `docker-compose.ai-egress.yml` khi chạy bằng Compose.
- **Gói miễn phí chỉ dùng dữ liệu giả.** Google dùng nội dung gửi qua gói này để cải thiện sản phẩm. Chưa bật cho người dùng thật.
- Key gửi qua header, không nằm trong URL. Log chỉ có mã HTTP và mã lý do của Gemini, không có key, prompt, output hoặc nguyên văn thông báo lỗi.
- Request đặt `store: false` để không ghi log nội dung ở project Google.

Thử với key thật. Script tự chạy service trong container, gửi 5 request mẫu (3 draft, 2 moderation) và **tiêu tốn quota**. CI không chạy script này.

```powershell
docker build -t uitconnect-ai:gemini ai-service
$dir = (Resolve-Path ai-service).Path
docker run --rm --env-file ai-service/.env -v "${dir}/check_generation.py:/srv/check_generation.py:ro" uitconnect-ai:gemini python check_generation.py
```

| Log | Nguyên nhân thường gặp |
| --- | --- |
| `status=400 reason=API_KEY_INVALID` | Key sai hoặc đã xóa |
| `status=403` | Key hoặc project bị chặn |
| `status=404` | Sai `GEMINI_MODEL` hoặc tài khoản không dùng được model đó |
| `status=429` | Hết quota của gói |
| `Gemini connection failed` | Container không có mạng ra ngoài |

## Readiness và giới hạn tài nguyên dùng chung

| Trạng thái | HTTP | Điều kiện |
| --- | --- | --- |
| `ready` | 200 | Có ít nhất một capability bật và tất cả capability bật đều sẵn sàng |
| `degraded` | 200 | Một capability sẵn sàng, capability khác đang bật nhưng chưa phục vụ được |
| `unavailable` | 503 | Không có capability nào sẵn sàng, kể cả khi tắt cả hai |

Compose dùng mã HTTP của `/ready`. CoreAPI cần kiểm tra thêm cờ `embeddings` hoặc `generation` tương ứng với tác vụ. Danh sách `disabled` phân biệt chức năng đã tắt với chức năng đang khởi động hoặc gặp lỗi. Khi MiniLM tải lỗi, kiểm tra model và cấu hình, sau đó khởi động lại.

| Cấu hình | Embedding | Generation |
| --- | --- | --- |
| Bật chức năng | `AI_EMBEDDING_ENABLED=true` | `AI_GENERATION_ENABLED=false` |
| Deadline (ms) | `AI_EMBEDDING_TIMEOUT_MS=1000` | `AI_GENERATION_TIMEOUT_MS=15000` |
| Slot đồng thời | `AI_EMBEDDING_CONCURRENCY=1` | `AI_GENERATION_CONCURRENCY=3` |
| Request mỗi phút | `AI_EMBEDDING_REQUESTS_PER_MINUTE=120` | `AI_GENERATION_REQUESTS_PER_MINUTE=20` |

Generation có thêm `AI_GENERATION_PROVIDER` (trống, `fake` hoặc `gemini`) và `AI_GENERATION_MAX_OUTPUT_TOKENS=2048` (256–8192, tính cả token suy luận). Deadline mặc định của Generation là 15000 ms để kết thúc trước giới hạn 20 giây dự kiến của CoreAPI.

Generation dùng giá trị ban đầu để thử nghiệm, cần điều chỉnh theo quota và latency thực tế. Mỗi capability có bộ đếm riêng trên từng tiến trình. Deadline cho phép 1–120000 ms, concurrency 1–4 và rate limit 1–10000 trong cửa sổ trượt 60 giây. Ba biến cũ `AI_TIMEOUT_MS`, `AI_CONCURRENCY`, `AI_REQUESTS_PER_MINUTE` vẫn áp dụng cho Embedding khi chưa đặt biến mới tương ứng.

### Tích hợp Draft và Discussion

`Runtime.start_generation()` chỉ tạo provider khi `runtime.generation.enabled` bật, rồi đặt `ready = True`. Khi dừng, `stop_generation()` đặt lại `False` và đóng provider. Provider mới cần theo `ModelProvider` trong `providers.py` và được thêm vào `create_provider()`. Dùng chung cơ chế sau cho cả hai router.

```python
async with request.app.state.runtime.generation.admit(request):
    return await request.app.state.runtime.provider.generate(model_request)
```

`admit` xác thực Bearer token trước khi kiểm tra readiness, rate limit và slot. Phần xử lý I/O phải dùng client bất đồng bộ hỗ trợ hủy request và timeout. Không dùng `embedding_pool` cho provider. Với ONNX, slot được trả ngay khi công việc kết thúc. Nếu request bị hủy hoặc timeout trước khi native inference kết thúc, slot vẫn được giữ đến khi worker thực sự hoàn tất.

## Tài nguyên và vòng đời embedding

| Biến | Mặc định | Phạm vi |
| --- | ---: | --- |
| `AI_MAX_BATCH` | 8 | 1–8 đoạn |
| `AI_CACHE_ENTRIES` | 512 | 0–4096, đặt 0 để tắt |
| `AI_CACHE_TTL` | 300 | 1–3600 giây |
| `ORT_THREADS` | 1 | 1–4 luồng intra-op. Inter-op bằng 1 |

Một tiến trình dùng một ONNX session. Cache LRU dùng khóa SHA-256 của revision và nội dung, chỉ lưu vector float32 cùng metadata. 512 vector chiếm khoảng 768 KiB chưa gồm chi phí quản lý. Cache chỉ tái sử dụng kết quả còn hạn. Mục hết hạn có thể nằm trong RAM đến khi bị ghi đè hoặc loại bỏ. Các đoạn giống nhau trong cùng batch chỉ encode một lần. Các cache miss được gộp thành một lượt inference.

PR 3 cần lưu ánh xạ bài viết và phiên bản nội dung ở CoreAPI. Khi tạo hoặc sửa bài, precompute các đoạn mới theo batch, loại ánh xạ cũ khi xóa hoặc ẩn bài. Khi nâng revision, kiểm tra lại checksum, khởi động service mới và rebuild index trước khi chuyển traffic. Không dùng lẫn vector của hai revision. Không gửi lại toàn bộ corpus trong từng lần tìm kiếm. CoreAPI giải phóng transaction trước remote call, sau đó kiểm tra lại quyền xem. Nếu AI tắt, lỗi, quá hạn hoặc response không hợp lệ, dùng lexical search hoặc baseline Feed. PR 2 chưa triển khai client, lưu trữ embedding hay fallback trong CoreAPI.

## Build, test và benchmark

Chạy từ thư mục gốc. Unit test không cần model hoặc mạng. CI kiểm thử Python 3.12 và 3.13. Docker mặc định dùng 3.12, thêm `--build-arg PYTHON_VERSION=3.13` vào lệnh build để thử 3.13. Benchmark cần thư mục model đã xác minh. Docker giới hạn cả server và tiến trình phát request trong cùng cgroup.

```powershell
docker build -t uitconnect-ai:pr2 ai-service
$dir = (Resolve-Path ai-service).Path
docker run --rm --network none --read-only --tmpfs /tmp:size=8m -v "${dir}/test_service.py:/srv/test_service.py:ro" -v "${dir}/test_generation.py:/srv/test_generation.py:ro" uitconnect-ai:pr2 python -m unittest -v test_service test_generation
$mounts = @('-v', "${dir}:/check:ro", '-v', "${dir}/models:/srv/models:ro")
docker run --rm --network none --read-only @mounts --cpus 1 --memory 1g --memory-swap 1g uitconnect-ai:pr2 python /check/benchmark.py
docker run --rm --network none --read-only @mounts --cpus 0.1 --memory 512m --memory-swap 512m uitconnect-ai:pr2 python /check/benchmark.py
```

Script trả mã lỗi nếu workload tuần tự không hoàn thành. Khi cập nhật dependency, chạy từ `ai-service/` và review thay đổi trước khi build lại.

```sh
uv pip compile requirements.in --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --generate-hashes --only-binary :all: --no-header --no-annotate --quiet -o requirements.txt
```

### Kết quả Docker local ngày 22/12/2026

Linux x86_64, Python 3.12, ONNX Runtime CPU, 1 thread, 1 slot, deadline 1000 ms. Máy hỗ trợ AVX2 và AVX-VNNI, không có AVX512-VNNI. Model thực tế đã qua warmup và inference trên máy này. Tên file không bảo đảm tương thích với mọi CPU. Chưa xác minh ARM64 hay CPU của Render/VPS.

Mỗi nhóm cache miss và cache hit chạy 24 request HTTP tuần tự trên loopback sau warmup. Cache miss dùng truy vấn khác nhau, cache hit lặp lại cùng một đoạn. Bài thử đồng thời dùng 4 luồng gửi tổng cộng 24 request. Bài thử batch gồm 4 request, mỗi request có 8 đoạn dài khoảng 90 từ. Benchmark tăng rate limit lên 500 request/phút để tách giới hạn concurrency khỏi quota.

| Chỉ số | 0.1 CPU, 512 MiB | 1 CPU, 1 GiB |
| --- | ---: | ---: |
| Tải model và warmup | 12.397 s | 2.123 s |
| Từ lúc chạy process tới readiness | 19.40 s | 2.83 s |
| Cache miss p50 / p95 | 93.29 / 101.09 ms | 5.30 / 6.32 ms |
| Cache miss thành công mỗi giây | 17.12 | 186.02 |
| Cache hit p50 / p95 | 1.46 / 93.03 ms | 1.41 / 1.91 ms |
| Cache hit thành công mỗi giây | 59.89 | 666.23 |
| 4 luồng, HTTP 200 / 429 | 3 / 21 | 3 / 21 |
| Batch dài thành công | 0/4 | 4/4 |
| Peak RSS server quan sát được | 539.1 MiB | 567.4 MiB |
| cgroup oom_kill | 1 | 0 |

Ở mức 512 MiB, batch đầu trả 504 và ba lần tiếp theo trả 429. Tiến trình bị hệ điều hành dừng với mã -9. Peak RSS lấy từ VmHWM của riêng server, có tính các trang dùng chung. Cgroup tính bộ nhớ theo cách khác và áp giới hạn cho cả nhóm tiến trình. Ở mức 1 GiB, batch dài có p50/p95 bằng 161.00/203.13 ms. Mẫu 4 batch còn nhỏ. Cả hai cấu hình từ chối 21/24 request khi gửi dồn vì chỉ có một slot. Cần kiểm tra lại tải thực tế và fallback trước khi tăng concurrency.

Truy vấn “điện toán đám mây” có cosine 0.728 với “Cloud computing” và 0.093 với “University football tournament”. Đây là smoke test cho embedding Việt–Anh. Chất lượng retrieval, ngưỡng và RRF thuộc PR 3. Khi chạy Compose thử nghiệm với SQLite và mã nguồn backend hiện tại gắn vào image local, CoreAPI trả 200 tại /health cả trước, trong và sau khi AI chạy.

## Checklist bàn giao cho Bình

- [ ] Chưa bật AI trên Render Free với cấu hình đã đo. [Render Free](https://render.com/docs/free) có thể đưa service về trạng thái ngủ sau 15 phút không nhận traffic và dùng chung 750 giờ miễn phí mỗi tháng theo workspace. Cold start của nền tảng có thể kéo dài khoảng một phút, ngoài thời gian tải model đo local.
- [ ] Thử staging trên VPS hoặc instance từ 1 CPU, 1 GiB dành riêng cho AI. Kiểm tra RAM khi bổ sung provider của Duy. Đo lại peak RSS, concurrency, tỷ lệ 429, thời gian khởi động và timeout trên máy đích. Chưa có kết quả staging hoặc production.
- [ ] Với Render, dùng build context `ai-service/`, Dockerfile trong thư mục này, cấp model khi build bằng `--build-arg BUNDLE_MODEL=true` hoặc triển khai image đã bundle và xác minh. Với VPS có thể mount thư mục model đã provision vào `/srv/models:ro`. Chạy một worker, cấu hình PORT và probe /ready.
- [ ] Với VPS, chỉ bind vào loopback nếu reverse proxy cùng máy hoặc địa chỉ mạng riêng mà proxy truy cập được. Riêng [Render Web Service](https://render.com/docs/web-services#port-binding) yêu cầu đặt `AI_BIND_HOST=0.0.0.0` trong cấu hình của dịch vụ trên Render và dùng `PORT` do nền tảng cấp. Không dùng cấu hình này làm mặc định cho local hoặc Compose.
- [ ] Cấp token độc lập theo môi trường bằng secret manager. Dùng HTTPS, kiểm tra chứng chỉ, giới hạn nguồn gọi ở reverse proxy nếu có thể. Không đưa token vào URL, log, Docker build args hay frontend.
- [ ] Kiểm tra token sai, model thiếu/hỏng, cold start, timeout, 429, dữ liệu sai và AI bị dừng. Giữ feature flags CoreAPI tắt đến khi PR 3 qua smoke test và Bình phê duyệt. Khi rollback, tắt tính năng bên CoreAPI trước khi dừng service.
