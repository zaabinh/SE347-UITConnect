# AI Service dùng chung của UITConnect

PR 2 triển khai phần embeddings cho Chiều theo [kiến trúc dùng chung](https://github.com/zaabinh/SE347-UITConnect/blob/c811e40/docs/development/ARCHITECTURE.md) và phạm vi [#7](https://github.com/zaabinh/SE347-UITConnect/issues/7), [#9](https://github.com/zaabinh/SE347-UITConnect/issues/9), [#11](https://github.com/zaabinh/SE347-UITConnect/pull/11). Duy có thể bổ sung router Draft/Discussion và provider Gemini trong cùng ứng dụng FastAPI và Dockerfile. Các endpoint đó chưa có trong PR này. API key của provider chỉ thuộc AI Service. Network local hiện chặn kết nối ra ngoài, cần thống nhất chính sách outbound trước khi tích hợp provider.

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
docker compose @dc exec -T ai-service python -c "from urllib.request import urlopen; print(urlopen('http://ai-service:8080/ready').read())"
docker compose @dc stop ai-service
```

Mặc định Compose chạy không có AI. Overlay tạo network nội bộ `ai_private` cho backend và AI Service. Không publish cổng AI ra host. Muốn thử cả stack, dùng `docker compose @dc up -d --build` với cấu hình DB local đã chuẩn bị. Backend không có `depends_on` tới AI. URL nội bộ dự kiến cho PR 3 là `http://ai-service:8080`. HTTP chỉ dành cho môi trường local cách ly.

Khi chạy trực tiếp, service chỉ lắng nghe trên `127.0.0.1` nếu `AI_BIND_HOST` trống hoặc chưa đặt. Compose đặt hostname và `AI_BIND_HOST` thành `ai-service` để lắng nghe trên địa chỉ của container trong mạng `ai_private`. Benchmark luôn dùng loopback.

## API nội bộ

- `GET /health` trả 200 khi tiến trình phục vụ HTTP, kể cả lúc model đang tải.
- `GET /ready` trả 200 với `{"embeddings":true}` sau khi xác minh file, nạp model và warmup. Khi chưa sẵn sàng, trả 503 với `{"embeddings":false}`. Nếu tải lỗi, kiểm tra file và cấu hình rồi khởi động lại.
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

## Tài nguyên và vòng đời embedding

| Biến | Mặc định | Phạm vi |
| --- | ---: | --- |
| `AI_TIMEOUT_MS` | 1000 | 1–30000 ms, gồm đọc body và chờ inference |
| `AI_CONCURRENCY` | 1 | 1–4 request đồng thời, từ chối ngay khi đầy |
| `AI_MAX_BATCH` | 8 | 1–8 đoạn |
| `AI_REQUESTS_PER_MINUTE` | 120 | 1–10000, cửa sổ trượt theo tiến trình |
| `AI_CACHE_ENTRIES` | 512 | 0–4096, đặt 0 để tắt |
| `AI_CACHE_TTL` | 300 | 1–3600 giây |
| `ORT_THREADS` | 1 | 1–4 luồng intra-op. Inter-op bằng 1 |

Một tiến trình dùng một ONNX session. Cache LRU dùng khóa SHA-256 của revision và nội dung, chỉ lưu vector float32 cùng metadata. 512 vector chiếm khoảng 768 KiB chưa gồm chi phí quản lý. Cache chỉ tái sử dụng kết quả còn hạn. Mục hết hạn có thể nằm trong RAM đến khi bị ghi đè hoặc loại bỏ. Các đoạn giống nhau trong cùng batch chỉ encode một lần. Các cache miss được gộp thành một lượt inference.

PR 3 cần lưu ánh xạ bài viết và phiên bản nội dung ở CoreAPI. Khi tạo hoặc sửa bài, precompute các đoạn mới theo batch, loại ánh xạ cũ khi xóa hoặc ẩn bài. Khi nâng revision, kiểm tra lại checksum, khởi động service mới và rebuild index trước khi chuyển traffic. Không dùng lẫn vector của hai revision. Không gửi lại toàn bộ corpus trong từng lần tìm kiếm. CoreAPI giải phóng transaction trước remote call, sau đó kiểm tra lại quyền xem. Nếu AI tắt, lỗi, quá hạn hoặc response không hợp lệ, dùng lexical search hoặc baseline Feed. PR 2 chưa triển khai client, lưu trữ embedding hay fallback trong CoreAPI.

## Build, test và benchmark

Chạy từ thư mục gốc. Unit test không cần model hoặc mạng. Benchmark cần thư mục model đã xác minh. Docker giới hạn cả server và tiến trình phát request trong cùng cgroup.

```powershell
docker build -t uitconnect-ai:pr2 ai-service
$dir = (Resolve-Path ai-service).Path
docker run --rm --network none --read-only --tmpfs /tmp:size=8m -v "${dir}/test_service.py:/srv/test_service.py:ro" uitconnect-ai:pr2 python -m unittest -v test_service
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
