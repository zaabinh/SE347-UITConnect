"""Run inside the service image with this directory mounted at /check."""
import concurrent.futures
import json
import math
import os
import secrets
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

BASE = "http://127.0.0.1:8080"
TOKEN = secrets.token_hex(32)


def call(items=None, path="/internal/v1/embeddings", token=TOKEN):
    body = json.dumps({"items": items}).encode() if items is not None else None
    request = urllib.request.Request(BASE + path, body, {
        "Authorization": "Bearer " + token, "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)


def measure(label, items, threads=1, count=24):
    def send(i):
        start = time.monotonic()
        try:
            code, _ = call(items(i))
        except OSError:
            code = "transport_error"
        return code, 1000 * (time.monotonic() - start)

    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
        start = time.monotonic()
        results = list(pool.map(send, range(count)))
        seconds = time.monotonic() - start
    times = sorted(t for code, t in results if code == 200)
    print(label, dict(Counter(code for code, _ in results)), f"ok/s={len(times)/seconds:.2f}")
    if times:
        print(f"p50={statistics.median(times):.2f}ms p95={times[math.ceil(.95*len(times))-1]:.2f}ms")
    return times


def run(server, start):
    live = None
    while time.monotonic() - start < 120:
        if server.poll() is not None:
            raise RuntimeError(f"server exited {server.returncode}")
        try:
            if live is None and call(path="/health")[0] == 200:
                live = time.monotonic() - start
            if call(path="/ready")[1].get("embeddings"):
                break
        except OSError:
            pass
        time.sleep(.1)
    else:
        raise TimeoutError("service unavailable")
    print(f"live={live:.2f}s ready={time.monotonic()-start:.2f}s")
    texts = ["điện toán đám mây", "Cloud computing", "University football tournament"]
    items = [{"id": str(n), "text": text} for n, text in enumerate(texts)]
    assert call(items, token="invalid")[0] == 401
    assert call(items * 3)[0] == 422
    assert call([{"id": "1", "text": "hi " * 200}])[0] == 422
    assert call([{"id": "1", "text": "x" * 33000}])[0] == 413
    code, result = call(items)
    assert code == 200, code
    assert result["dimension"] == 384
    assert [row["id"] for row in result["items"]] == ["0", "1", "2"]
    vectors = [row["vector"] for row in result["items"]]
    scores = [sum(a*b for a, b in zip(vectors[0], v, strict=True)) for v in vectors]
    assert scores[1] > scores[2]
    print("cosine", scores)
    for vector in vectors:
        assert len(vector) == 384
        assert math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-5)

    def fresh(i):
        return [{"id": "q", "text": f"Cloud computing course number {i}"}]

    cold = measure("miss", fresh)
    warm = measure("hit", lambda _: items[:1])
    measure("concurrency=4", lambda i: fresh(i+100), threads=4)
    time.sleep(1)
    status_path = Path(f"/proc/{server.pid}/status")
    print("before batch", [l for l in status_path.read_text().splitlines() if l.startswith("VmHWM:")])
    batches = measure("batch=8", lambda i: [
        {"id": str(k), "text": f"Lecture {i} section {k} " + "cloud " * 90} for k in range(8)
    ], count=4)
    if server.poll() is None:
        status = status_path.read_text().splitlines()
        print([line for line in status if line.startswith(("VmHWM:", "VmRSS:"))])
    if len(cold) != 24 or len(warm) != 24 or len(batches) != 4:
        raise RuntimeError("Sequential workload incomplete")


if __name__ == "__main__":
    start = time.monotonic()
    process = subprocess.Popen([sys.executable, "main.py"], env={
        **os.environ, "AI_SERVICE_TOKEN": TOKEN, "AI_EMBEDDING_REQUESTS_PER_MINUTE": "500", "PORT": "8080",
        "AI_BIND_HOST": "127.0.0.1",
    })
    try:
        run(process, start)
    finally:
        if process.poll() is None:
            process.terminate()
        print("server_exit", process.wait(timeout=30))
        events = Path("/sys/fs/cgroup/memory.events")
        if events.exists():
            print(events.read_text())
