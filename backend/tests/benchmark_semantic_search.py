"""Offline SS-01..03 experiment, explicitly invoked, outside normal pytest discovery.

Run from backend with python -m pytest -q -s tests/benchmark_semantic_search.py
Set SEARCH_MODEL to a local ONNX file next to tokenizer.json. Omit for baseline.
Set SEARCH_PROFILE to small (default), base, or mini. Use one process per model.
Tested with onnxruntime 1.32.0, tokenizers 0.21.4, numpy 2.5.5, psutil 7.2.2.
Local onnx/model.onnx revisions (no network calls):
small: intfloat/multilingual-e5-small 614241f622f53c4eeff9890bdc4f31cfecc418b3
base: intfloat/multilingual-e5-base d128750597153bb5987e10b1c3493a34e5a4502a
mini: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 e8f8c211226b894fcb81acc59f3b34ba3efd5f42
For small and mini, onnx/model_qint8_avx512_vnni.onnx is also supported.
MiniLM additionally compares truncation to sliding windows on synthetic long posts.
"""

import math
import os
import re
import unicodedata
from pathlib import Path
from statistics import mean
from time import perf_counter, process_time

from app.modules.feed.application import get_posts_feed
from app.modules.posts.models import Post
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
    ("làm việc nhóm", "Kỹ năng cộng tác", "Phân công nhiệm vụ và phối hợp trong dự án."),
    ("Docker", "Docker", "Package a service in a container."),
    ("cau truc du lieu", "Cấu trúc dữ liệu", "Ngăn xếp và hàng đợi."),
    ("software delivery", "Continuous deployment", "Automate application releases."),
    ("cách nuôi cá cảnh", "", ""), ("chọn giày chạy bộ", "", ""),
    ("lịch sử Ai Cập", "", ""), ("piano lessons", "", ""),
    ("weather in Rome", "", ""), ("how to cook pasta", "", ""),
]


# Additional cross-language cases, never used to choose the rejection threshold.
# Their documents are added only after evaluating the original 41-document index.
CROSS_LANGUAGE = {
    "vi-en": [
        ("cách đăng nhập bằng hai bước", "Two-factor authentication", "Protect accounts with a second verification step."),
        ("tự động sao lưu dữ liệu", "Scheduled backups", "Keep a nightly copy of your files."),
        ("vì sao máy tính quá nóng", "Laptop overheating", "Dust blocks airflow and raises processor temperatures."),
        ("tìm chu trình trong đồ thị", "Cycle detection", "Use depth-first traversal to identify loops in directed graphs."),
        ("làm sao để nói trước đám đông", "Public speaking", "How to present your project confidently to an audience."),
        ("nhận dạng giọng nói", "Speech recognition", "Convert recorded audio into text."),
        ("lập kế hoạch chi tiêu sinh viên", "Budgeting at university", "Track expenses and plan your monthly spending."),
        ("phân biệt hàng đợi và ngăn xếp", "Queues versus stacks", "First in first out compared with last in first out."),
        ("quy trình xét tốt nghiệp", "Graduation requirements", "Check your credits and submit a degree application."),
        ("tích hợp thanh toán trực tuyến", "Payment gateway integration", "Accept online payments in an e-commerce application."),
    ],
    "en-vi": [
        ("how to choose a thesis supervisor", "Tìm giảng viên hướng dẫn", "Liên hệ thầy cô để làm khóa luận."),
        ("recover accidentally deleted files", "Khôi phục tệp đã xóa", "Cứu dữ liệu trong thùng rác."),
        ("why does my battery drain so fast", "Pin máy tính nhanh hết", "Giảm ứng dụng chạy nền để tiết kiệm điện."),
        ("detect spam email", "Lọc thư rác", "Nhận biết thư quảng cáo không mong muốn."),
        ("how to reserve a study room", "Đặt phòng tự học", "Chọn khung giờ sử dụng phòng học nhóm."),
        ("data visualization with charts", "Trực quan hóa dữ liệu", "Biểu diễn số liệu bằng biểu đồ cột."),
        ("chess club", "Câu lạc bộ cờ vua", "Sinh hoạt và thi đấu cờ vào cuối tuần."),
        ("wireless network keeps disconnecting", "Mạng không dây chập chờn", "Cách xử lý khi kết nối liên tục bị ngắt."),
        ("convert a photo to editable text", "Nhận dạng ký tự quang học", "Trích xuất chữ từ ảnh chụp tài liệu."),
        ("exchange student program", "Trao đổi sinh viên quốc tế", "Học một học kỳ tại trường đối tác nước ngoài."),
    ],
}


def report(name, cases, results, times):
    ranks = [result.index(target) + 1 if target in result else 0
             for (_, _, target), result in zip(cases, results, strict=True) if target is not None]
    negatives = [bool(result) for (_, _, target), result in zip(cases, results) if target is None]
    top1 = {group: sum(bool(r) and r[0] == target for (g, _, target), r in zip(cases, results)
                       if g == group) for group in dict.fromkeys(g for g, _, t in cases if t is not None)}
    hit = mean(0 < rank <= 5 for rank in ranks)
    ndcg = mean(1 / math.log2(1 + rank) if 0 < rank <= 5 else 0 for rank in ranks)
    mrr = mean(1 / rank if rank else 0 for rank in ranks)
    latency = ""
    if times:
        p50, p95 = [sorted(times)[math.ceil(len(times) * p) - 1] * 1000 for p in (.5, .95)]
        latency = f"p50/p95={p50:.2f}/{p95:.2f}ms "
    errors = f"false positives={sum(negatives)}/{len(negatives)} " if negatives else ""
    print(f"{name}: P@5={hit/5:.3f} R@5={hit:.3f} NDCG@5={ndcg:.3f} MRR={mrr:.3f} "
          f"{errors}{latency}top1={top1}")
    print("missed top1:", [q for (_, q, target), r in zip(cases, results)
                            if target is not None and (not r or r[0] != target)])


def test_search_benchmark(posts_db):
    db, author, _, viewer, original = posts_db
    original.status = "pending"
    docs, cases, dev = {}, [], []
    for group, rows in [*CASES.items(), ("dev", CALIBRATION)]:
        for query, title, body in rows:
            pid = None
            if title:
                post = Post(user_id=author.id, title=title, content=body, status="active")
                db.add(post)
                db.flush()
                pid = post.id
                docs[pid] = f"{title}. {body}"
            (dev if group == "dev" else cases).append((group, query, pid))
    db.commit()
    assert len(cases) == 40 and len(docs) == 41
    print("SQLite, 41 active documents, 12 calibration queries, 40 test queries")

    def lexical(q):
        rows = get_posts_feed(db, viewer, search=q, page_size=50, hybrid=True)["items"]
        assert all(row["id"] in docs for row in rows)
        return [row["id"] for row in rows]

    lexical("warmup")
    times, results = [], []
    for _ in range(3):
        results = []
        for _, query, _ in cases:
            start = perf_counter()
            results.append(lexical(query))
            times.append(perf_counter() - start)
    report("Current feed (SQLite)", cases, results, times)
    model = os.environ.get("SEARCH_MODEL") or os.environ.get("E5_MODEL")
    if not model:
        return
    benchmark_model(Path(model), docs, dev, cases, results)


def fold(text):
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def benchmark_model(path, docs, dev, cases, lexical_results):
    import numpy as np
    import onnxruntime as ort
    import psutil
    from tokenizers import Tokenizer

    profile = os.environ.get("SEARCH_PROFILE", "small")
    dimensions, limit = {"small": (384, 512), "base": (768, 512), "mini": (384, 128)}[profile]
    query_prefix, doc_prefix = ("", "") if profile == "mini" else ("query: ", "passage: ")
    proc = psutil.Process()
    before = proc.memory_info().rss
    start = perf_counter()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(path.with_name("tokenizer.json")))
    tokenizer.enable_truncation(max_length=limit)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    load = perf_counter() - start

    def embed_batch(batch):
        ids = np.array([x.ids for x in batch], dtype=np.int64)
        mask = np.array([x.attention_mask for x in batch], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = session.run(None, {x.name: inputs[x.name] for x in session.get_inputs()})[0]
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        return (pooled / np.linalg.norm(pooled, axis=1, keepdims=True)).astype(np.float32)

    def encode(texts):
        return embed_batch(tokenizer.encode_batch(texts))

    def index(texts):
        return np.vstack([encode([doc_prefix + text for text in texts[i:i+8]])
                          for i in range(0, len(texts), 8)])

    start = perf_counter()
    ids = list(docs)
    vectors = index(list(docs.values()))
    index_time = perf_counter() - start
    assert vectors.shape == (len(docs), dimensions) and np.isfinite(vectors).all()

    def search(query):
        scores = vectors @ encode([query_prefix + query])[0]
        return sorted(zip(scores.tolist(), ids), reverse=True)

    # Maximize balanced answer/no-answer accuracy on dev only. Prefer a lower cutoff on ties.
    calibration = [(search(q)[0][0], target is not None) for _, q, target in dev]
    cutoffs = sorted({-1.0, 1.01, *(s for s, _ in calibration)})
    threshold = max(cutoffs, key=lambda t: sum((s >= t) == positive for s, positive in calibration))
    times = []
    cpu = process_time()
    for _ in range(3):
        ranked = []
        for _, q, _ in cases:
            start = perf_counter()
            ranked.append(search(q))
            times.append(perf_counter() - start)
    cpu_ms = 1000 * (process_time() - cpu) / len(times)
    mem = proc.memory_info()
    print(f"{profile} {path.name} load={load:.2f}s index={index_time:.2f}s CPU={cpu_ms:.2f}ms/query "
          f"RSS delta={(mem.rss-before)/2**20:.1f}MiB total={mem.rss/2**20:.1f}MiB "
          f"threshold={threshold:.5f}")
    raw = [[pid for _, pid in row] for row in ranked]
    filtered = [[pid for score, pid in row if score >= threshold] for row in ranked]
    report("Raw", cases, raw, times)
    report("Filtered", cases, filtered, times)
    # Offline RRF only. Reuse the two result sets to isolate ranking quality.
    fused = []
    for keywords, semantic in zip(lexical_results, filtered):
        scores = {}
        for source in (keywords, semantic):
            for rank, pid in enumerate(source, 1):
                scores[pid] = scores.get(pid, 0) + 1 / (60 + rank)
        fused.append(sorted(scores, key=lambda pid: (scores[pid], pid in keywords, pid), reverse=True))
    report("RRF (quality only)", cases, fused, None)

    # Exploratory ablation after inspecting errors. Keep the primary test scores above.
    folded_docs = {pid: fold(doc) for pid, doc in docs.items()}
    augmented = []
    for (_, query, _), row in zip(cases, fused):
        exact = [pid for pid, doc in folded_docs.items() if fold(query) in doc]
        augmented.append(list(dict.fromkeys(exact + row)))
    report("RRF + accent folding (exploratory)", cases, augmented, None)

    # Diagnose shared components of the embedding space using only the unlabeled corpus.
    center = vectors.mean(axis=0)
    centered = vectors - center
    centered /= np.maximum(np.linalg.norm(centered, axis=1, keepdims=True), 1e-9)
    centered_results = []
    for _, query, _ in cases:
        q = encode([query_prefix + query])[0] - center
        similarities = centered @ (q / max(np.linalg.norm(q), 1e-9))
        centered_results.append([ids[i] for i in np.argsort(-similarities)])
    report("Centered raw (exploratory)", cases, centered_results, None)

    extra, targets = [], []
    for group, rows in CROSS_LANGUAGE.items():
        for query, title, body in rows:
            pid = max(ids) + 1
            ids.append(pid)
            targets.append((group, query, pid))
            extra.append(f"{title}. {body}")
    vectors = np.vstack([vectors, index(extra)])
    assert len(targets) == 20 and len(ids) == len(vectors) == 61
    cross = [search(query) for _, query, _ in targets]
    report("Cross raw", targets, [[pid for _, pid in row] for row in cross], None)
    report("Cross filtered", targets, [[pid for score, pid in row if score >= threshold]
                                       for row in cross], None)
    if profile == "mini":
        benchmark_windows(tokenizer, embed_batch, encode, ids, vectors, cases, dev, targets, extra, threshold)


# Two more paraphrases per positive calibration topic. No evaluation labels here.
DEV_ALIASES = {
    "tối ưu truy vấn": ("speed up a slow query", "cải thiện hiệu năng SQL"),
    "image segmentation": ("chia ảnh thành nhiều vùng", "separate regions of a picture"),
    "làm việc nhóm": ("teamwork skills", "cách phối hợp với các thành viên dự án"),
    "Docker": ("đóng gói ứng dụng trong container", "containerize my service"),
    "cau truc du lieu": ("data structures", "học cấu trúc dữ liệu"),
    "software delivery": ("tự động phát hành phần mềm", "deploy releases automatically"),
}
DEV_NEGATIVES = (
    "how to play tennis", "vẽ tranh màu nước", "mountain climbing", "sửa xe máy",
    "best beaches", "luyện thi bằng lái", "diet for runners", "cách pha trà",
    "rent a bicycle", "hướng dẫn làm vườn", "music composition", "mua vé tàu",
)


def select_threshold(dev, rows, recall_weight=1):
    """Balance recall@5 against correct rejection. Use the midpoint between observed scores."""
    hits, misses = [], []
    for (_, _, target), row in zip(dev, rows, strict=True):
        if target is None:
            misses.append(row[0][0])
        else:
            hits.append(next((s for s, pid in row[:5] if pid == target), -math.inf))
    values = sorted({s for s in hits + misses if math.isfinite(s)})
    cutoffs = [-1.0, *((a + b) / 2 for a, b in zip(values, values[1:])), 1.01]

    def utility(t):
        recall = mean(s >= t for s in hits)
        specificity = mean(s < t for s in misses)
        return recall_weight * recall + specificity, recall

    return max(cutoffs, key=utility)


def benchmark_windows(tokenizer, embed_batch, encode, ids, vectors, cases, dev, targets, extra, old):
    """Move each target passage through three positions, holding the other 41 docs fixed."""
    import numpy as np

    dev = dev + [("dev", q, pid) for _, key, pid in dev if pid is not None for q in DEV_ALIASES[key]]
    dev.extend(("dev", q, None) for q in DEV_NEGATIVES)
    negatives = [("negative", q, None) for q in (
        "lịch thi đấu bóng đá", "giá vé xe buýt", "how to grow tomatoes", "hướng dẫn nấu phở",
        "learn to swim", "thủ tục làm hộ chiếu", "electronic circuit soldering",
        "solar panels", "guitar chords", "các loại đá quý",
    )]
    assert {q for _, q, _ in dev}.isdisjoint(q for _, q, _ in cases + targets + negatives)
    # Encode singly, as in serving. Dynamic INT8 scales can depend on batch composition.
    queries = np.vstack([encode([q]) for _, q, _ in dev + cases + targets + negatives])

    def rank(matrix):
        return [sorted(zip(row.tolist(), ids[:len(row)]), reverse=True) for row in queries @ matrix.T]

    def summarize(label, samples, rows, threshold):
        hits = [next((i for i, (s, pid) in enumerate(row, 1) if pid == target and s >= threshold), 0)
                for (_, _, target), row in zip(samples, rows, strict=True) if target is not None]
        false = [row[0][0] >= threshold for (_, _, target), row in zip(samples, rows) if target is None]
        print(f"{label} cutoff={threshold:.5f} top1={hits.count(1)}/{len(hits)} "
              f"top5={sum(0 < i <= 5 for i in hits)}/{len(hits)} "
              f"ndcg5={mean(1/math.log2(1+i) if 0 < i <= 5 else 0 for i in hits):.3f} "
              f"FP={sum(false)}/{len(false)}")

    fixed = len(ids) - len(extra)
    rows = rank(vectors[:fixed])
    balanced = select_threshold(dev, rows[:len(dev)])
    recall = select_threshold(dev, rows[:len(dev)], recall_weight=2)
    policies = [("Original", old), ("Balanced", balanced), ("Recall", recall), ("Probe", 0.4)]
    for name, cutoff in policies:
        summarize(name + " short", cases, rows[len(dev):len(dev)+len(cases)], cutoff)
    rows = rank(vectors)[len(dev)+len(cases):]
    for name, cutoff in policies:
        summarize(name + " cross", targets + negatives, rows, cutoff)

    # Synthetic neutral context in the same language as each target passage.
    context = {
        "vi-en": "The workshop took place on campus last week. Participants shared examples and "
                 "discussed the main points. The following notes summarize questions from the audience. ",
        "en-vi": "Buổi sinh hoạt diễn ra tại trường vào tuần trước. Các bạn chia sẻ ví dụ và "
                 "thảo luận theo nhóm. Dưới đây là phần ghi chép các câu hỏi của người tham dự. ",
    }
    texts = [context[group] * n + passage + " " + context[group] * (10 - n)
             for n in (0, 5, 10) for (group, _, _), passage in zip(targets, extra, strict=True)]
    tokenizer.no_padding()
    tokenizer.no_truncation()
    lengths = [len(x.ids) for x in tokenizer.encode_batch(texts)]
    print(f"Long docs: {min(lengths)}..{max(lengths)} tokens, {len(texts)} placements")
    assert min(lengths) > 256
    pad = tokenizer.token_to_id("<pad>")
    for size, overlap, mode in ((128, 0, "truncate"), (128, 0, "window"), (128, 24, "window"),
                                (64, 16, "window"), (128, 0, "sentences")):
        start = perf_counter()
        tokenizer.enable_truncation(max_length=size, stride=overlap)
        chunks, offsets = [], []
        for text in texts:
            offsets.append(len(chunks))
            pieces = [text]
            if mode == "sentences":
                # Two consecutive sentences, stride one. Do not use target boundaries.
                sentences = re.split(r"(?<=[.!?])\s+", text.strip())
                pieces = [" ".join(sentences[i:i+2]) for i in range(max(1, len(sentences)-1))]
            for first in tokenizer.encode_batch(pieces):
                chunks.append(first)
                if mode != "truncate":
                    chunks.extend(first.overflowing)
        batches = []
        for i in range(0, len(chunks), 8):
            batch = chunks[i:i+8]
            width = max(len(chunk.ids) for chunk in batch)
            for chunk in batch:
                chunk.pad(width, pad_id=pad, pad_token="<pad>")
            batches.append(embed_batch(batch))
        matrix = np.vstack(batches)
        elapsed = perf_counter() - start
        assert np.isfinite(matrix).all()
        # One score per post, even if several chunks match.
        sims = np.maximum.reduceat(queries @ matrix.T, offsets, axis=1)
        assert sims.shape[1] == len(texts)
        label = f"window={size}/{overlap}" if mode == "window" else mode
        print(f"{label} vectors={len(chunks)} index_ms/post={elapsed*1000/len(texts):.2f}")
        short_scores = queries @ vectors[:fixed].T
        combined = []
        for position, scores in zip(("start", "middle", "end"), np.split(sims, 3, axis=1)):
            merged = np.hstack((short_scores, scores))[len(dev)+len(cases):]
            results = [sorted(zip(row.tolist(), ids), reverse=True) for row in merged]
            combined.extend(results)
            summarize(position, targets + negatives, results, old)
        for name, cutoff in [("Raw", -1), *policies]:
            summarize(label + " " + name, (targets + negatives) * 3, combined, cutoff)
