"""Opt-in MiniLM benchmark. Hand labels are independent of the seed post tags."""
import json
import math

import pytest
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from app.core.ai_client import AIServiceClient
from app.core.config import settings
from app.modules.posts.models import Tag
from app.modules.users.models import User
from app.modules.posts.repository import suggestion_catalog
from app.modules.posts.tag_schemas import TagSuggestionRequest
from app.modules.posts.tag_suggestions import MIN_SEMANTIC_SCORE, TagEmbeddings, rank, words
from test_posts_transactions import posts_db  # noqa: F401
from test_tag_suggestions import editor, suggest  # noqa: F401

# Ten drafts per language group. Keep short, informal titles and sparse manual labels.
DRAFTS = {
    "vi": [
        ("Học giải thuật", "Nên luyện quy hoạch động từ đâu?", "algorithm"),
        ("Tìm chỗ thực tập", "Cách viết hồ sơ xin việc cho sinh viên năm ba", "intern"),
        ("Đóng gói ứng dụng", "Muốn chạy cùng môi trường trên máy mọi người", "docker"),
        ("Học máy nhập môn", "Mình đang thử phân loại ảnh", "machinelearning"),
        ("Làm đồ án nhóm", "Mọi người chia việc thế nào?", "doan"),
        ("Tìm tài liệu ôn thi", "Xin đề cương và đề các năm trước", "tailieu"),
        ("Thi lập trình", "Mẹo thi đấu giải thuật trong thời gian ngắn", "cp algorithm"),
        ("Đánh giá môn học", "Học kỳ vừa rồi bài tập nhiều quá", "reviewmonhoc"),
        ("Phát triển giao diện", "Cần học gì để làm trang web đẹp?", "frontend"),
        ("Tuyển đội thi", "Cùng làm sản phẩm trong 24 giờ", "hackathon"),
    ],
    "en": [
        ("React rendering", "Avoid unnecessary component updates", "react frontend"),
        ("Summer internship", "How should I prepare for a backend interview?", "intern backend"),
        ("Training a classifier", "Machine learning with small datasets", "machinelearning"),
        ("Docker for development", "Containerize a FastAPI service", "docker fastapi"),
        ("Database migration", "Moving documents to MongoDB", "mongodb"),
        ("Flutter navigation", "Building a mobile app", "flutter"),
        ("Object detection", "Trying YOLOv8 for traffic signs", "yolov8 machinelearning"),
        ("Dynamic programming", "How do I learn algorithms?", "algorithm"),
        ("SQL Server indexes", "Speeding up database queries", "sqlserver"),
        ("Hackathon tips", "Building a demo in a weekend", "hackathon"),
    ],
    "mixed": [
        ("Ôn SE104", "Review môn sau final", "se104 reviewmonhoc"),
        ("Deploy Next.js", "Trang frontend bị lỗi khi build", "nextjs frontend"),
        ("Xin lab CS221", "Cần tài liệu ôn tập", "cs221 tailieu"),
        ("Học FastAPI", "Làm backend cho app của lớp", "fastapi backend"),
        ("CS114 cuối kỳ", "Train model machine learning trên Kaggle", "cs114 machinelearning"),
        ("NT208 có khó không?", "Review sau khi làm đồ án web", "nt208 reviewmonhoc doan"),
        ("Tìm team Hackathon UIT", "Còn thiếu một bạn mobile", "hackathon uit"),
        ("Luyện competitive programming", "Chia sẻ thuật toán đồ thị", "cp algorithm"),
        ("Ôn MA003", "Xin tài liệu và đề thi cũ", "ma003 tailieu"),
        ("Intern frontend", "Phỏng vấn React cần ôn gì?", "intern frontend react"),
    ],
}


HOLDOUT = {
    "vi": [
        ("Đệ quy và quy hoạch động", "Làm sao tránh quá thời gian khi giải bài?", "algorithm"),
        ("Thông báo tuyển sinh viên năm cuối", "Cơ hội thực tập tại công ty phần mềm", "intern"),
        ("Bài giảng và đề cũ", "Tổng hợp tài liệu theo chương", "tailieu"),
        ("Nhận xét học phần", "Thầy chấm khá kỹ, bài tập nhiều", "reviewmonhoc"),
        ("Cuộc thi lập trình", "Luyện thi đấu cá nhân ở đâu?", "cp"),
        ("Khóa luận hay đồ án", "Nhóm mình cần chọn đề tài tốt nghiệp", "doan"),
        ("Làm trang bán hàng", "Cách căn chỉnh giao diện điện thoại", "frontend"),
        ("Huấn luyện mô hình", "Chia dữ liệu kiểm thử cho bài toán dự báo", "machinelearning"),
        ("Máy chủ trả lỗi", "Tối ưu thời gian phản hồi của dịch vụ", "backend"),
        ("Thi sáng tạo phần mềm", "Tìm đồng đội làm sản phẩm trong hai ngày", "hackathon"),
    ],
    "en": [
        ("Next.js routing", "Which frontend router should I use?", "nextjs frontend"),
        ("FastAPI dependencies", "Build a small Python service", "fastapi backend"),
        ("Post a course review", "My first semester experience", "reviewmonhoc"),
        ("Docker layers", "How to shrink container images", "docker"),
        ("React hooks", "Handling stale component state", "react frontend"),
        ("Preparing for an intern role", "Applying to summer positions", "intern"),
        ("Flutter state", "First mobile project", "flutter"),
        ("MongoDB collections", "Document model and indexes", "mongodb"),
        ("Binary search", "An efficient algorithm for sorted data", "algorithm"),
        ("Classifying reviews", "Getting started with supervised learning", "machinelearning"),
    ],
    "mixed": [
        ("Cài SQL Server", "Cấu hình Docker để test", "sqlserver docker"),
        ("Review CS114", "Môn này cần biết Python không?", "cs114 reviewmonhoc"),
        ("Deploy FastAPI", "Tách module backend như thế nào?", "fastapi backend"),
        ("Ôn tập NT208", "Có bạn nào share slide không?", "nt208 tailieu"),
        ("YOLOv8 train bị lỗi", "Nhận diện xe với dataset nhỏ", "yolov8 machinelearning"),
        ("Team React", "Tìm bạn code giao diện", "react frontend"),
        ("SE104 lab", "Cách chia task khi làm đồ án", "se104 doan"),
        ("Hackathon cuối tuần", "Tìm bạn học UIT", "hackathon uit"),
        ("Intern mobile", "Có nên học Flutter?", "intern flutter"),
        ("CS221 final", "Tổng hợp tài liệu để ôn thi", "cs221 tailieu"),
    ],
}


def keyword_baseline(tags, title, content):
    # Mirror frontend/features/tags/suggestions.ts with empty interests/selection.
    headline, body = words(title), words(content)
    ranked = [(4 * (words(t) in headline) + 2 * (words(t) in body), t) for t in tags]
    return [t for score, t in sorted(ranked, key=lambda r: (-r[0], r[1])) if score][:5]


NEGATIVES = {"off_topic": [
    ("Công thức làm bánh mì", "", ""),
    ("Mất thẻ sinh viên ở nhà xe", "", ""),
    ("Cách chăm sóc hoa lan", "", ""),
    ("Tìm mèo lạc", "Mèo màu vàng có đeo chuông.", ""),
    ("How to fold a paper crane", "", ""),
    ("Weekend picnic", "What snacks should I bring?", ""),
    ("Đổi lịch tập yoga", "", ""),
    ("Mua áo mưa ở đâu?", "", ""),
]}


class MeasuredEmbeddings(TagEmbeddings):
    async def scores(self, catalog, title, content):
        self.last = await super().scores(catalog, title, content)
        assert self.last is not None and len(self.last) == len(catalog), "AI fallback during benchmark"
        return self.last


@pytest.mark.parametrize("corpus", [DRAFTS, HOLDOUT, NEGATIVES], ids=["pilot", "holdout", "negative"])
def test_tag_recall(editor, corpus):
    http, db = editor
    data = json.loads((Path(__file__).parents[1] / "scripts/data.json").read_text(encoding="utf8"))
    names = {name.lower() for name in data["tags"]}
    # Replace the isolated fixture catalog with exactly the seed names.
    for tag in db.query(Tag).all():
        if tag.name not in names:
            db.delete(tag)
        else:
            names.remove(tag.name)
    db.add_all(Tag(name=t, slug=t) for t in sorted(names))
    db.query(User).update({"interest_tags": None})
    db.commit()
    tags = {t.name for t in db.query(Tag)}
    assert len(tags) == 25
    client = AIServiceClient(settings)
    runtime = TagEmbeddings(client)
    http.app.state.tag_embeddings = runtime
    results, durations = [], []
    try:
        suggest(http, title="Warmup", content="")
        assert len(runtime.cache) == len(tags)
        # Start a new measurement window with only the precomputed tag vectors.
        catalog = suggestion_catalog(db)
        db.rollback()
        metrics = {level: [] for level in (0, .30, .32, .35)}
        measured = MeasuredEmbeddings(client)
        measured.cache = runtime.cache.copy()
        http.app.state.tag_embeddings = measured
        for group, drafts in corpus.items():
            group_rows = []
            for title, content, labels in drafts:
                gold = set(labels.split())
                assert gold <= tags
                baseline = keyword_baseline(tags, title, content)
                start = perf_counter()
                items = suggest(http, title=title, content=content)
                durations.append(1000 * (perf_counter() - start))
                draft = TagSuggestionRequest(title=title, content=content)
                for level, rows in metrics.items():
                    ranked = rank(catalog, draft, "", measured.last, cutoff=level)
                    if level == MIN_SEMANTIC_SCORE:
                        assert ranked == items
                    hits = gold.intersection(item["name"] for item in ranked)
                    rows.append(len(hits) / len(gold) if gold else len(ranked))
                if not gold:
                    print(title, [item["name"] for item in items])
                    continue
                predicted = [item["name"] for item in items]
                group_rows.append(tuple(len(gold.intersection(ids))/len(gold)
                                        for ids in (baseline, predicted)))
            if group_rows:
                results.extend(group_rows)
                print(group, list(map(mean, zip(*group_rows))))
        assert not client.failures
        print("cutoff", {level: mean(rows) for level, rows in metrics.items()})
        if corpus is NEGATIVES:
            counts = metrics[MIN_SEMANTIC_SCORE]
            print("drafts with false positives", sum(n > 0 for n in counts), "/", len(counts))
            assert counts == [0] * len(NEGATIVES['off_topic'])
            return
        before, after = map(mean, zip(*results))
        print("Recall@5", before, after, "ms p50/p95", median(durations),
              sorted(durations)[math.ceil(.95 * len(durations))-1])
        assert len(results) >= 30 and after > before
    finally:
        http.portal.call(client.close)
