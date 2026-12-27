# Kiểm tra tính đúng đắn của Feed và kết quả benchmark local

## Quy tắc phân trang

**For You** với tùy chọn `latest` lấy tối đa **200 bài** đang hoạt động sau khi áp dụng bộ lọc tìm kiếm và tag. Hệ thống ưu tiên bài mới nhất, rồi đến ID lớn hơn nếu hai bài có cùng thời điểm đăng. Giới hạn 200 bài xác định phạm vi truy xuất (retrieval window). Dù rất phù hợp với người xem, bài cũ nằm ngoài phạm vi này vẫn không được đưa vào bước xếp hạng (ranking).

**Trending Feed** lấy tối đa 300 bài mới nhất thỏa điều kiện. **Following** luôn giới hạn kết quả trong các tác giả mà người xem theo dõi, kể cả khi sắp xếp theo Trending. Following với `latest` và các kiểu sắp xếp `most-liked`, `most-commented` dùng toàn bộ danh sách ID phù hợp khi không ở chế độ Trending. **Trending suggestions** có bộ lọc theo số giờ và công thức tính điểm riêng.

Khi người dùng tải trang đầu, hệ thống tạo thứ tự mới theo người xem, từ khóa, tag, chế độ Feed, cách sắp xếp và trạng thái bật/tắt Hybrid. Trending suggestions dùng khóa cache riêng có thêm số giờ. Kích thước trang không thuộc khóa cache để giao diện có thể tải lại nhiều bài cùng lúc rồi tiếp tục phân trang với số bài ít hơn.

Khi điểm xếp hạng bằng nhau, bài có ID lớn hơn đứng trước. Với MMR, hệ thống ưu tiên điểm liên quan (relevance) cao hơn, sau đó mới xét ID. Nếu người dùng tải trang tiếp theo khi cache không còn thứ tự đã lưu, hệ thống sẽ xếp hạng lại.

**Snapshot chỉ lưu thứ tự ID.** `total` và `total_pages` được tính theo số vị trí trong snapshot ban đầu. Trước khi trả từng trang, CoreAPI tải lại số lượt tương tác và thao tác của người xem, đồng thời kiểm tra trạng thái bài viết, bài gốc của bài chia sẻ, tag, từ khóa và quan hệ theo dõi. Nếu người xem mất quyền xem một bài, vị trí đó sẽ để trống cho đến khi tải lại trang đầu. Trang có thể trả về ít bài hơn để tránh kéo bài từ trang sau lên và làm lệch ranh giới phân trang.

Cache nằm trong bộ nhớ riêng của từng tiến trình, có TTL cố định 120 giây và chứa tối đa 512 mục với tổng cộng 150.000 ID. Hệ thống vẫn trả kết quả cho danh sách vượt giới hạn này nhưng không lưu vào cache.

Khi có Redis, kết quả tag thịnh hành và thứ tự ID của Trending Feed (không có từ khóa, không phải Following) và Trending suggestions được dùng chung cho mọi người xem trong **60 giây** (`backend/app/core/cache.py`). Vì vậy tải lại trang đầu có thể nhận thứ tự cũ tối đa 60 giây, nhưng bước đọc cuối ở trên vẫn chạy cho từng người xem. Khi Redis tắt, lỗi hoặc đầy, hệ thống xếp hạng lại từ SQL.

Thứ tự có thể thay đổi khi cache hết hạn, một mục bị loại khỏi cache, tiến trình khởi động lại, yêu cầu chuyển sang worker khác hoặc người dùng tải lại trang đầu với cùng bộ lọc. Các tab dùng cùng khóa cache sẽ chia sẻ thứ tự. Để duy trì các phiên độc lập trên nhiều worker, cần có kho lưu trữ dùng chung và mã định danh phiên được phê duyệt. PR này giữ nguyên các trường công khai của API v1.

## Chất lượng xếp hạng

Trong thư mục `backend/`, chạy `python -m pytest -q -s tests/test_hybrid_feed.py`.

Bộ dữ liệu mô phỏng gồm 10 người đọc và 25 bài viết thuộc 5 chủ đề. Mỗi người đọc có hai lượt thích làm dữ liệu đầu vào và ba bài phù hợp được giữ riêng để đánh giá (held-out positives). **Diversity@5** là khoảng cách Jaccard trung bình giữa các tập tag của từng cặp bài trong 5 kết quả đầu. **Coverage@5** là tỷ lệ số bài khác nhau xuất hiện trong 5 kết quả đầu của tất cả người đọc trên tổng số bài ứng viên.

| Phương pháp | Precision@5 | NDCG@5 | Diversity@5 | Coverage@5 |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 0.160 | 0.221 | 0.780 | 0.640 |
| Hybrid không dùng MMR | 0.440 | 0.742 | 0.360 | 0.960 |
| Hybrid + MMR | 0.440 | 0.742 | 0.700 | 0.920 |

Hybrid kết hợp bốn tín hiệu gồm nội dung (35%), lượt bình chọn của người dùng có sở thích tương đồng (30%), hồ sơ người xem (20%) và điểm baseline (15%). Hệ thống chuẩn hóa lại trọng số theo các tín hiệu có dữ liệu. MMR dùng trọng số relevance bằng 0.8.

Danh sách cá nhân hóa tập trung vào những chủ đề người xem quan tâm. MMR giúp Diversity@5 tăng từ 0.360 lên 0.700 so với Hybrid thuần. Tuy nhiên, **Diversity@5 vẫn giảm từ 0.780 xuống 0.700 so với baseline**. Coverage@5 cũng giảm nhẹ từ 0.960 xuống 0.920 khi thêm MMR vào Hybrid. Dữ liệu mô phỏng chưa đủ để kết luận về hiệu quả trên production hoặc xác định trọng số tối ưu.

## Hiệu năng trên máy local

Trong thư mục `backend/`, chạy `python -m pytest -q -s tests/benchmark_feed.py`.

Benchmark chạy trên Windows với Python 3.13 và SQLite lưu dữ liệu trên đĩa. Bộ dữ liệu gồm 401 bài đang hoạt động, 10 chủ đề mô phỏng và một người xem đã thích một bài. Mỗi cấu hình chạy khởi động (warmup) một lần, sau đó đo 40 lần gọi. Mỗi lần gọi lấy 16 bài và dùng một SQLAlchemy session riêng. Cấu hình 4 luồng mô phỏng các yêu cầu đồng thời của cùng một người xem.

Độ trễ được đo từ lúc gọi hàm ở tầng application đến khi hoàn tất việc tạo phản hồi. Số câu lệnh SQL loại trừ truy vấn tìm người xem. Thông lượng (throughput) tính cả thời gian tạo session và tìm người xem. Phép đo chưa bao gồm HTTP, độ trễ mạng hay SQL Server.

| Số luồng | Cách xếp hạng | Trang | Số câu lệnh SQL | p50 (ms) | p95 (ms) | Lượt gọi/giây |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Baseline | 1 | 8 | 16.6 | 23.3 | 54.7 |
| 1 | Hybrid + MMR | 1 | 10 | 37.7 | 48.1 | 26.6 |
| 1 | Dùng lại thứ tự từ cache | 2 | 4 | 4.9 | 6.6 | 182.5 |
| 4 | Baseline | 1 | 8 | 56.9 | 75.5 | 66.4 |
| 4 | Hybrid + MMR | 1 | 10 | 127.4 | 188.1 | 29.3 |
| 4 | Dùng lại thứ tự từ cache | 2 | 4 | 18.0 | 27.8 | 185.4 |

Mức sử dụng bộ nhớ cao nhất (peak working set) của tiến trình pytest, bao gồm cả fixtures, vào khoảng 100 MiB theo `Process.PeakWorkingSet64` trên Windows.

Khi đo riêng MMR qua 40 lần chạy với bài viết đã tải sẵn và điểm mô phỏng giảm dần, p50/p95 lần lượt là 0.42/0.77 ms với 50 ứng viên và 4.18/7.48 ms với 200 ứng viên. Số phép so sánh từng cặp tăng theo bậc hai của số ứng viên, còn bộ nhớ bổ sung tăng tuyến tính. Kết quả có thể thay đổi theo tải của máy và phân bố tag.

Giữ cấu hình mặc định `HYBRID_FEED_ENABLED=false`. Trong PR này, chỉ có thể bật Hybrid ở môi trường `development` và `test`.

Trước khi triển khai, cần đo lại trên SQL Server với nội dung bài viết sát thực tế, lịch sử tương tác dài hơn, nhiều người xem đồng thời và số worker tương ứng với môi trường triển khai. Phối hợp với người phụ trách triển khai để kiểm tra trên staging các trường hợp bài chia sẻ có bài gốc bị ẩn, thử lại yêu cầu (retry), chuyển trang và khởi động nguội (cold start).
