# Application Service, transaction và outbox

Hợp đồng REST API, DTO và endpoint được duy trì tại [API_CONTRACT.md](API_CONTRACT.md).

Router phân tích request, xác thực người gọi, gọi ca sử dụng (use case) và định
dạng response. `application.py` điều phối toàn bộ nghiệp vụ; `domain.py` quản lý
các quy tắc về trạng thái và quyền; `repository.py` quản lý truy vấn SQLAlchemy
và lưu dữ liệu. Các hàm trong `service.py` vẫn giữ tính tương thích tại những nơi
module khác đang sử dụng. Các thao tác đọc feed không commit transaction.

`app/db/uow.py` chịu trách nhiệm commit và rollback. Mỗi nghiệp vụ ghi dữ liệu
chạy trong `with UnitOfWork(db):`, sử dụng repository và chỉ commit một lần khi
kết thúc thành công. Nếu có lỗi, kể cả lỗi khi commit, toàn bộ thao tác sẽ được
rollback. Unit of Work sử dụng transaction hiện có của session vì bước xác thực
có thể đã mở transaction trước đó. Không cho phép lồng các Unit of Work; các thao
tác phối hợp phải dùng chung Unit of Work bên ngoài. Repository có thể gọi
`flush()` để lấy ID nhưng không được tự commit.

Nghiệp vụ chia sẻ bài viết lưu bản ghi chia sẻ, bài viết được chia sẻ, liên kết
tag và notification trong cùng một Unit of Work. Nghiệp vụ kiểm duyệt cũng gom
thay đổi trạng thái, nhật ký quản trị, tag và notification vào cùng transaction.
Notification được lưu trực tiếp trong database ứng dụng, đồng bộ và nguyên tử
với nghiệp vụ phát sinh: hoặc tất cả thay đổi được lưu, hoặc tất cả bị rollback.

Các sự kiện `domain.*` của bài viết, bình luận và báo cáo được ghi vào
`outbox_events` trong cùng transaction với thay đổi nghiệp vụ. Khi chưa có
consumer, sự kiện mới có trạng thái `deferred`. Worker email bỏ qua cả các
sự kiện `domain.*` đã ghi trước đó ở trạng thái `pending`, giữ nguyên payload
và số lần thử. Việc xử lý lại các bản ghi này cần được chốt khi có consumer.

Riêng luồng từ chối refresh token, session không hợp lệ được xóa và commit trong
một Unit of Work **trước khi** trả lỗi từ chối. Các lỗi khác vẫn rollback theo
quy tắc thông thường.

Refresh token được xoay bằng một cập nhật compare-and-set nguyên tử: token cũ
chỉ được thay bằng token mới một lần. Request refresh đồng thời dùng cùng token
cũ chỉ có một request thành công; request còn lại bị từ chối và không xóa session
đã được xoay. Nếu token cũ được dùng lại sau hơn 30 giây, session bị thu hồi vì
token có thể đã lộ. Database chỉ lưu SHA-256 của refresh token, token xác minh
và reset token.

Mọi access token mang ID session (`sid`). Đăng xuất, thu hồi session, đổi hoặc
đặt lại mật khẩu làm access token của session đó bị từ chối ngay.

Google OAuth callback chỉ đưa một authorization code một lần, có thời hạn năm
phút, vào URL frontend. Frontend trao đổi code tại `POST /auth/google/exchange`;
code được consume bằng cập nhật nguyên tử nên chỉ một request có thể nhận
session. Callback code được lưu dưới dạng SHA-256 hash, không lưu token trong URL.

Các endpoint auth công khai bị giới hạn theo IP (mặc định 100 lần/phút cho mỗi
endpoint). Đăng nhập và đổi mật khẩu bị giới hạn thêm theo tài khoản (10 lần/phút),
yêu cầu gửi email theo địa chỉ (3 lần/15 phút). Vượt giới hạn trả `429` kèm
`Retry-After`. Bộ đếm dùng chung qua Redis khi có `REDIS_URL`. Khi không có hoặc
Redis lỗi, mỗi tiến trình đếm riêng trong bộ nhớ: đăng nhập vẫn hoạt động nhưng
giới hạn thực tế nhân với số tiến trình.

## Triển khai migration bổ sung schema trước

Baseline cố định vẫn là `20261119_01`. Revision `20261119_02` là migration thuộc
giai đoạn **expand**, chỉ bổ sung bảng `outbox_events` và index phục vụ xử lý sự
kiện. Chạy migration trong một bước triển khai riêng, sau đó triển khai API và
worker:

```sh
cd backend
python -m scripts.migrate upgrade head
python -m app
# Chạy trong tiến trình/container riêng, dùng chung image và database với API:
python -m scripts.outbox_worker
```

Worker phải sử dụng cùng cấu hình và database với API. Cấu hình `RESEND_API_KEY`
và `MAIL_FROM` cho địa chỉ gửi đã được xác minh trên Resend. Nếu thiếu cấu hình
nhà cung cấp, việc gửi sẽ thất bại và được thử lại; nội dung email không bị ghi
vào log hoặc âm thầm loại bỏ. API không gửi email qua mạng trong transaction.
Nghiệp vụ đặt lại mật khẩu lưu token và sự kiện outbox `email.send` cùng nhau.
Các quyết định kiểm duyệt (duyệt, từ chối, ẩn hoặc xóa nội dung, khóa và mở khóa tài
khoản) cũng đưa email cho người bị ảnh hưởng vào outbox trong cùng transaction.
Response chung của API được giữ nguyên; email thực tế được gửi bất đồng bộ.

### Triển khai xác minh email và băm token

User chưa xác minh email không đăng nhập được. Thực hiện theo thứ tự:

1. Chạy outbox worker và gửi thử một email thật. Không có worker thì user mới
   không nhận được liên kết xác minh.
2. Kiểm tra tài khoản cũ sẽ bị chặn:
   `SELECT COUNT(*) FROM users WHERE is_verified = 0 AND status = 'active'`.
   Những user này phải dùng chức năng gửi lại email ở trang `/verify-email`.
3. Chạy migration tới `20261227_07` ngay trước khi thay API. API cũ không đọc
   được token đã băm, nên refresh và đặt lại mật khẩu lỗi trong khoảng giữa.
4. Triển khai API, sau đó frontend.

Migration `20261227_07` không đảo ngược được. Nếu quay về API cũ, user phải đăng
nhập lại và các liên kết trong email đã gửi không còn dùng được.

Với Docker Compose, lệnh `docker compose --profile outbox up --build` bật worker
tùy chọn. Lệnh khởi động API mặc định vẫn là `python -m app`. Trên Render hoặc
môi trường khác, chạy tiến trình/container nền riêng bằng lệnh
`python -m scripts.outbox_worker`. Đợt refactor này chưa tạo worker trả phí hoặc
thay đổi cấu hình triển khai từ xa. Phải chạy migration trước khi khởi động cả
API và worker phiên bản mới.

## Gửi sự kiện và phục hồi khi có lỗi

Worker nhận quyền xử lý sự kiện bằng một lệnh cập nhật database có điều kiện,
rồi commit quyền xử lý trước khi gọi nhà cung cấp email. Nhiều worker chạy đồng
thời không thể cùng sở hữu một quyền xử lý còn hiệu lực. Quyền này có thời hạn
năm phút (lease), cho phép worker khác tiếp quản nếu worker trước bị dừng đột
ngột. Khi hoàn tất, hệ thống kiểm tra token của quyền xử lý để ngăn worker cũ
xác nhận nhầm sự kiện đã được tiếp quản. Request HTTP có thời gian chờ tối đa
20 giây cho mỗi thao tác mạng. Khi nhận SIGTERM/SIGINT, worker ngừng lấy sự kiện mới và xử lý xong sự
kiện hiện tại trước khi thoát.

Nếu gửi thất bại, worker thử lại với khoảng chờ tăng theo cấp số nhân, tối đa
tám lần gửi. Lần gửi bị ngắt do worker dừng đột ngột cũng được tính; nếu lần thứ
tám bị ngắt, `last_error` là `LeaseExpired`. Sau đó, sự kiện chuyển sang trạng thái `failed` để người vận hành
kiểm tra. `last_error` chỉ lưu tên lớp ngoại lệ, không lưu response của nhà cung
cấp, token hoặc nội dung email. Khi xác nhận xử lý thành công, payload được xóa
vì có thể chứa liên kết đặt lại mật khẩu riêng tư. Cần giới hạn quyền truy cập
payload của các sự kiện đang chờ hoặc đã thất bại, đồng thời xóa sự kiện thất bại
không còn cần thiết theo chính sách lưu trữ của ứng dụng.

Cơ chế gửi theo nguyên tắc **at least once**: sự kiện có thể được gửi lại nếu
worker bị dừng sau khi nhà cung cấp đã chấp nhận email nhưng trước khi database
ghi nhận kết quả. UUID cố định của sự kiện được gửi qua header `Idempotency-Key`
cho Resend để hạn chế gửi trùng. Resend lưu khóa này trong 24 giờ, nên cơ chế này
không bảo đảm gửi đúng một lần trong mọi khoảng thời gian; xem
[tài liệu về idempotency của Resend](https://resend.com/docs/dashboard/emails/idempotency-keys).
Trước khi gửi lại payload email cũ, phải kiểm tra thời hạn token đặt lại mật khẩu
và lịch sử gửi. Lệnh `python -m scripts.outbox_worker --once` xử lý tối đa một
sự kiện rồi thoát.

Khi worker ngừng chạy, sự kiện vẫn được lưu bền vững trong hàng đợi. HTTP response
thành công không đồng nghĩa email đã được gửi ngay. API không tự thay đổi schema
hoặc khởi động worker khi startup.

## Theo dõi worker

Mỗi lần xử lý ghi một dòng log chỉ gồm ID sự kiện, số lần thử và tên lớp lỗi:

| Log | Mức | Ý nghĩa |
| --- | --- | --- |
| `delivered` | INFO | Resend đã chấp nhận email; chưa chứng minh email đã vào hộp thư |
| `will retry` | WARNING | Gửi lỗi, sẽ tự thử lại |
| `lease lost` | WARNING | Worker khác đã tiếp quản sự kiện; kết quả của worker này bị bỏ qua |
| `failed permanently` | ERROR | Đã hết số lần thử, cần người vận hành xử lý |
| `Outbox dispatch failed` | ERROR | Không truy cập được hàng đợi, thường do database |

Kiểm tra hàng đợi (chỉ đọc, không gửi email, không in payload hoặc người nhận):

```sh
python -m scripts.outbox_worker --status
# {"pending": 0, "processing": 0, "failed": 0, "overdue": 0, "healthy": true}
```

Lệnh trả exit code 1 khi có sự kiện `failed` hoặc `overdue`, nên có thể dùng cho
cron hoặc công cụ giám sát. `overdue` là số sự kiện đã đến hạn hoặc bị giữ quá 10
phút: worker đang dừng, bị treo hoặc không xử lý kịp.

## Xử lý sự kiện `failed`

Không chọn cột `payload` khi điều tra vì cột này chứa email và liên kết riêng tư.
Thực hiện trên đúng database và thay `<event-id>` bằng ID trong log.

1. Tìm sự kiện và nguyên nhân:

   ```sql
   SELECT id, event_type, attempts, last_error, created_at
   FROM dbo.outbox_events WHERE status = 'failed' ORDER BY created_at;
   ```

2. Sửa nguyên nhân trước. `HTTPError`: Resend từ chối, kiểm tra API key, `MAIL_FROM`
   và log trên Resend. `URLError`/`TimeoutError`: lỗi mạng. `RuntimeError`: thiếu
   `RESEND_API_KEY` hoặc Resend không trả ID. `LeaseExpired`: worker bị dừng khi đang
   gửi; kiểm tra Resend vì email có thể đã được gửi.
3. Chỉ gửi lại nếu nội dung còn giá trị. Liên kết đặt lại mật khẩu hết hạn sau 30
   phút: không gửi lại, người dùng cần yêu cầu liên kết mới. Sau 24 giờ, Resend
   không còn chống trùng theo ID sự kiện.

   ```sql
   UPDATE dbo.outbox_events
   SET status = 'pending', attempts = 0, available_at = SYSUTCDATETIME(), last_error = NULL
   WHERE id = '<event-id>' AND status = 'failed';
   ```

4. Nếu không gửi lại, xóa sự kiện để không giữ payload riêng tư:

   ```sql
   DELETE FROM dbo.outbox_events WHERE id = '<event-id>' AND status = 'failed';
   ```

5. Chạy lại `--status` và xác nhận `healthy` là `true`.

## Kiểm chứng

Chạy `python -m pytest -q`. Các bài kiểm tra transaction sử dụng database SQLite
riêng biệt và chủ động gây lỗi sau các bước flush, tạo notification, liên kết
tag, đưa sự kiện vào outbox và tại bước commit. Chúng cũng kiểm tra quyền sở hữu
dữ liệu, thời hạn quyền xử lý và cơ chế thử lại của outbox. Danh sách route công
khai được đối chiếu để bảo đảm tính tương thích API.

Lệnh `python -m scripts.verify_migrations` tạo một database SQL Server dùng riêng
cho kiểm thử, chạy và xác minh baseline, kiểm tra việc tiếp nhận schema có sẵn
và khóa migration, áp dụng migration outbox, đối chiếu metadata ORM, mô phỏng gửi
email, cho hai worker tranh cùng một sự kiện, kiểm tra giới hạn khi worker dừng đột
ngột và kiểm tra quy trình expand/backfill/contract. Sau đó, script chỉ xóa
database kiểm thử vừa tạo; không thay đổi database ứng dụng được cấu hình và
không gửi email thật.
