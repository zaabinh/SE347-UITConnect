"""Opt-in benchmark against the real private AI Service and temporary SQLite."""
import json
import math
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from sqlalchemy.orm import sessionmaker

from app.core.ai_client import AIServiceClient, REVISION
from app.core.config import settings
from app.modules.feed import repository
from app.modules.feed.search import concept_scores, fuse, lexical_rank, similarity
from app.modules.posts.models import Post
from scripts.index_embeddings import reconcile
from test_feed_upload_api import feed_client  # noqa: F401
from test_posts_transactions import posts_db  # noqa: F401


# Each pair is one information need and its single target. Only title/body are indexed.
# The first column is never encoded. Unanswerable queries have no document.
CASES = {
    "vi-vi": [
        ("học máy", "Học máy", "Nhập môn phân loại dữ liệu bằng cây quyết định."),
        ("xin học bổng", "Hồ sơ xin học bổng", "Các giấy tờ chứng minh thành tích học tập."),
        ("làm sao đăng ký môn", "Đăng ký học phần", "Các bước chọn lớp trên cổng đào tạo."),
        ("nơi ở cho sinh viên", "Ký túc xá", "Hướng dẫn thuê phòng và đóng tiền điện nước."),
        ("mất mật khẩu", "Khôi phục tài khoản", "Đặt lại thông tin đăng nhập qua email."),
    ],
    "en-en": [
        ("binary search", "Binary search", "Find an element in a sorted array in logarithmic time."),
        ("unit testing", "Unit testing", "Isolate dependencies with mocks in pytest."),
        ("reduce page load time", "Website performance", "Compress images and defer JavaScript."),
        ("undo my last commit", "Recovering from a Git mistake", "Revert a change safely on a shared branch."),
        ("how do I prevent memory leaks", "Managing object lifetimes", "Release unused resources and avoid retained references."),
    ],
    "vi-en": [
        ("trí tuệ nhân tạo", "Artificial intelligence", "Introduction to intelligent agents and reasoning."),
        ("cách chuẩn bị phỏng vấn thực tập", "Internship interview preparation", "Practice questions for software engineering interns."),
        ("cách thiết kế cơ sở dữ liệu", "Relational database design", "Organize tables and relationships with normalization."),
        ("mạng máy tính", "Computer networks", "How routers forward packets over the Internet."),
        ("nhận diện khuôn mặt", "Face recognition", "Compare facial features in digital photographs."),
    ],
    "en-vi": [
        ("object oriented programming", "Lập trình hướng đối tượng", "Đóng gói, kế thừa và đa hình."),
        ("cloud computing", "Điện toán đám mây", "Thuê máy chủ ảo theo nhu cầu."),
        ("how to write a resume", "Viết hồ sơ xin việc", "Trình bày kỹ năng và kinh nghiệm trong CV."),
        ("tuition fees", "Hướng dẫn đóng học phí", "Thời hạn thanh toán theo học kỳ."),
        ("natural language processing", "Xử lý ngôn ngữ tự nhiên", "Tách từ và phân tích cảm xúc văn bản."),
    ],
    "synonym": [
        ("tìm đồng đội", "Tuyển thành viên", "Nhóm đồ án cần thêm người làm giao diện."),
        ("hạn chót nộp bài", "Thời điểm kết thúc nhận báo cáo", "Lịch gửi đồ án cuối kỳ."),
        ("đổi lịch thi", "Điều chỉnh ngày kiểm tra", "Thủ tục chuyển ca thi cuối kỳ."),
        ("job openings", "We are hiring", "Vacancies for junior mobile developers."),
        ("fix bugs", "Debugging techniques", "Track down software defects using breakpoints."),
    ],
    "exact": [
        ("SE347", "SE347", "Đề cương môn công nghệ web."),
        ("C++", "C++", "Templates and smart pointers."),
        ("C#", "C#", "Building desktop applications with .NET."),
        ("HTTP 404", "HTTP 404", "The requested resource was not found."),
        ("useEffect", "React useEffect", "Quản lý tác vụ phụ trong component."),
    ],
    "no-accent": [
        ("do thi", "Đồ thị", "Tìm đường đi ngắn nhất với Dijkstra."),
        ("an toan thong tin", "An toàn thông tin", "Cách nhận biết thư lừa đảo."),
        ("lap trinh di dong", "Lập trình di động", "Xây dựng ứng dụng Android đầu tiên."),
        ("thu vien truong", "Thư viện trường", "Hướng dẫn mượn sách giáo trình."),
        ("he dieu hanh", "Hệ điều hành", "Điều phối tiến trình và quản lý bộ nhớ."),
    ],
    "negative": [(q, "", "") for q in (
        "công thức làm bánh mì", "vòng đời của bướm", "volcanic eruptions",
        "chăm sóc cây hoa lan", "how to tune a violin",
    )],
}

# Separate queries and topics for selecting a rejection threshold, never scored as test cases.
CALIBRATION = [
    ("tối ưu truy vấn", "SQL query optimization", "Choosing indexes for a faster query."),
    ("image segmentation", "Phân đoạn ảnh", "Chia hình ảnh thành các vùng đối tượng."),
    ("phối hợp công việc", "Kỹ năng cộng tác", "Phân công nhiệm vụ và phối hợp trong dự án."),
    ("Docker", "Docker", "Package a service in a container."),
    ("cau truc du lieu", "Cấu trúc dữ liệu", "Ngăn xếp và hàng đợi."),
    ("software delivery", "Continuous deployment", "Automate application releases."),
    ("cách nuôi cá cảnh", "", ""), ("chọn giày chạy bộ", "", ""),
    ("lịch sử Ai Cập", "", ""), ("flute lessons", "", ""),
    ("weather in Rome", "", ""), ("how to cook pasta", "", ""),
]

CASES["mixed"] = [
    ("học Python cho beginner", "Python for beginners", "Introduction to programming with Python."),
    ("đăng ký English club", "Join the English club", "Registration for new members."),
    ("ôn thi database", "Ôn tập cơ sở dữ liệu", "Luyện đề thi cuối kỳ SQL."),
    ("tìm internship", "Internship positions", "Summer placements for students."),
    ("học cloud computing", "Introduction to cloud computing", "A guide to virtual servers."),
]


THRESHOLDS = sorted([i / 100 for i in range(35, 51)] + [.474])
# Calibration topics and locked acceptance queries are disjoint.
TUNE = {
    "internship": ("intern",), "database": ("SQL", "MongoDB"),
    "algorithms": ("giải thuật",), "machine learning": ("AI/ML", "train model"),
    "teamwork": ("teamwork",), "authentication": ("JWT",),
    "học đàn violin": (), "vật lý hạt nhân": (), "khóa học nấu ăn": (),
    "bóng chuyền": (), "vẽ tranh": (), "guitar chords": (),
}
ACCEPTANCE = {
    "học thuật toán": ("giải thuật",), "cơ sở dữ liệu": ("SQL Server", "MongoDB"),
    "bảo mật đăng nhập": ("JWT",), "làm việc nhóm": ("nhóm", "teamwork"),
    "container": ("Docker",), "học máy": ("AI/ML", "train model"),
    "thực tập": ("intern",), "piano lessons": (), "công thức làm bánh mì": (),
    "sửa xe máy": (), "địa lý": (), "vũ trụ": (),
}


def metrics(rows):
    # Each positive query has one relevant document, so AP@5 = reciprocal rank@5.
    positives = [(pid, ids) for pid, ids in rows if pid]
    negatives = [ids for pid, ids in rows if not pid]
    ranks = [ids.index(pid) + 1 if pid in ids[:5] else 0 for pid, ids in positives]
    recall = mean(bool(rank) for rank in ranks)
    ndcg = mean(1 / math.log2(rank + 1) if rank else 0 for rank in ranks)
    mrr = mean(1 / rank if rank else 0 for rank in ranks)
    fpr = mean(bool(ids) for ids in negatives) if negatives else 0
    return tuple(round(value, 4) for value in (recall/5, recall, ndcg, mrr, fpr))


def test_real_embeddings(feed_client):
    http, db, viewer, first, second = feed_client
    first.status = second.status = "pending"
    targets = {}
    queries = [("dev", *row) for row in CALIBRATION]
    queries.extend((name, *row) for name, group in CASES.items() for row in group)
    for _, _, title, content in queries:
        if title:
            post = Post(user_id=viewer.id, title=title if len(title)>=5 else title+" guide", content=content, status="active")
            db.add(post)
            db.flush()
            targets[title] = post.id
    db.commit()
    viewer_id = viewer.id
    factory = sessionmaker(db.get_bind())
    db.rollback()
    cfg = settings.model_copy(update={"ai_service_enabled": True, "semantic_search_enabled": True})
    service = AIServiceClient(cfg)
    http.app.state.settings = cfg
    http.app.state.ai_client = service
    with http:
        try:
            start = perf_counter()
            assert http.portal.call(reconcile, factory, service) == (len(targets), 0)
            print("indexed", len(targets), "seconds", round(perf_counter()-start, 3))
            with factory() as session:
                query = repository.feed_ids(session, viewer_id, "", "", "for-you")
                docs = repository.documents(session, query)
                blobs = repository.indexed_vectors(session, docs, REVISION)
            rows = []
            times = []
            for name, text, title, _ in queries:
                start = perf_counter()
                result = http.get("/api/v1/feed", params={"search": text, "page_size": 50})
                times.append(1000 * (perf_counter() - start))
                assert result.status_code == 200
                ids = [row["id"] for row in result.json()["items"]]
                vector, = http.portal.call(service.embed, [text])
                scores = {pid: similarity(vector, blob) for pid, blob in blobs.items()}
                literal = lexical_rank(text, docs)
                expected = fuse(literal, concept_scores(text, docs, scores), cfg.semantic_threshold, cfg.semantic_rrf_k)
                assert ids == expected[:50], name
                if name != "dev" and title and targets[title] not in ids[:5]:
                    print("miss@5", text)
                rows.append((name, targets.get(title), literal, scores, ids))
            print("p50/p95 ms", round(median(times), 2), round(sorted(times)[math.ceil(.95*len(times))-1], 2))
            print("P@5 R@5 NDCG@5 MRR@5 FPR")
            for threshold in THRESHOLDS:
                print("dev", threshold, metrics([
                    (pid, fuse(lex, scores, threshold, cfg.semantic_rrf_k))
                    for name, pid, lex, scores, _ in rows if name == "dev"]))
            test = [row for row in rows if row[0] != "dev"]
            print("lexical", metrics([(pid, lex) for _, pid, lex, _, _ in test]))
            print("semantic", metrics([(pid, fuse([], scores, cfg.semantic_threshold, cfg.semantic_rrf_k))
                                      for _, pid, _, scores, _ in test]))
            print("before", metrics([(pid, fuse(lex, scores, .474, 60))
                                     for _, pid, lex, scores, _ in test]))
            result = metrics([(pid, ids) for _, pid, _, _, ids in test])
            print("hybrid", result)
            assert result[1] >= .825 and not result[-1]
            for group in CASES:
                if group != "negative":
                    print(group, metrics([(pid, ids) for name, pid, _, _, ids in test if name == group]))
        finally:
            http.portal.call(service.close)


def test_seed_search(feed_client):
    http, db, viewer, first, second = feed_client
    first.status = second.status = "pending"
    data = json.loads((Path(__file__).parents[1] / "scripts/data.json").read_text(encoding="utf8"))
    for row in data["posts"]:
        db.add(Post(title=row["title"], content=row["content"], user_id=viewer.id,
                    status=row["status"], slug=row["key"]))
    db.commit()
    uid = viewer.id
    factory = sessionmaker(db.get_bind())
    db.rollback()
    cfg = settings.model_copy(update={"ai_service_enabled": True, "semantic_search_enabled": True})
    service = AIServiceClient(cfg)
    http.app.state.settings = cfg
    http.app.state.ai_client = service
    with http:
        try:
            assert http.portal.call(reconcile, factory, service) == (51, 0)
            with factory() as session:
                docs = repository.documents(session, repository.feed_ids(session, uid, "", "", "for-you"))
                blobs = repository.indexed_vectors(session, docs, REVISION)
            titles = {d.id: d.title for d in docs}
            rows = {}
            for text, hints in (TUNE | ACCEPTANCE).items():
                gold = {i for i, title in titles.items() if any(h in title for h in hints)}
                assert bool(gold) == bool(hints)
                vector, = http.portal.call(service.embed, [text])
                scores = {i: similarity(vector, blob) for i, blob in blobs.items()}
                rows[text] = (gold, lexical_rank(text, docs), scores, concept_scores(text, docs, scores))

            def evaluate(split, cutoff, method):
                hits, false = [], []
                for text in split:
                    gold, lex, raw, boosted = rows[text]
                    ids = fuse(lex, boosted if method else raw, cutoff, 60)
                    if gold:
                        hits.append(bool(gold.intersection(ids[:5])))
                    else:
                        false.append(bool(ids))
                return round(mean(hits), 3), round(mean(false), 3)

            for cutoff in THRESHOLDS:
                print("tune", cutoff, evaluate(TUNE, cutoff, False), evaluate(TUNE, cutoff, True))
            print("cutoff only", evaluate(ACCEPTANCE, cfg.semantic_threshold, False))
            print("seed before/after", evaluate(ACCEPTANCE, .474, False),
                  evaluate(ACCEPTANCE, cfg.semantic_threshold, True))
            for text in ACCEPTANCE:
                gold, lex, raw, boosted = rows[text]
                response = http.get("/api/v1/feed", params={"search": text})
                assert response.status_code == 200
                ids = [item["id"] for item in response.json()["items"]]
                assert ids == fuse(lex, boosted, cfg.semantic_threshold, 60)[:10]
                print(text, titles[ids[0]] if ids else "-", bool(gold.intersection(ids[:5])))
                if text in ("cơ sở dữ liệu", "làm việc nhóm"):
                    assert ids and ids[0] in gold
                if text in ("piano lessons", "công thức làm bánh mì"):
                    assert not ids
        finally:
            http.portal.call(service.close)
