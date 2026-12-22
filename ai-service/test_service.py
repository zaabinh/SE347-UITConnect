"""Model-independent contract and failure tests. Run with unittest inside the image."""
import asyncio
import hashlib
import json
import os
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException, Request, Response

import artifacts
import main
from embeddings import MiniLM, PassageTooLong


class Fake:
    def embed(self, texts):
        return [[1.0] + [0.0] * 383 for _ in texts]


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.token = secrets.token_hex(32)
        env = patch.dict(os.environ, {"AI_SERVICE_TOKEN": self.token}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.runtime = main.Runtime()
        self.addCleanup(self.runtime.embedding_pool.shutdown)
        self.runtime.model = Fake()
        self.runtime.embeddings.ready = True
        main.app.state.runtime = self.runtime

    def request(self, items=None, token=None, content=b"application/json"):
        data = json.dumps({"items": items if items is not None else [{"id": "q", "text": "test"}]})
        async def receive():
            return {"type": "http.request", "body": data.encode(), "more_body": False}
        auth = "Bearer " + (self.token if token is None else token)
        return Request({"type": "http", "app": main.app, "headers": [
            (b"authorization", auth.encode()), (b"content-type", content)
        ]}, receive)

    async def error(self, code, **opts):
        request = self.request(**opts)
        with self.assertRaises(HTTPException) as raised:
            await main.embeddings(request)
        self.assertEqual(raised.exception.status_code, code)

    def test_bind_host_defaults_to_loopback(self):
        self.assertEqual(main.bind_host(), "127.0.0.1")
        os.environ["AI_BIND_HOST"] = " "
        self.assertEqual(main.bind_host(), "127.0.0.1")
        os.environ["AI_BIND_HOST"] = "ai-service"
        self.assertEqual(main.bind_host(), "ai-service")

    def test_internal_error_responses(self):
        paths = main.app.openapi()["paths"]
        errors = paths["/internal/v1/embeddings"]["post"]["responses"]
        self.assertEqual(set(errors), {"200", "401", "413", "415", "422", "429", "503", "504"})
        self.assertIn("503", paths["/ready"]["get"]["responses"])
        self.assertIsNone(main.app.openapi_url)

    async def test_validation(self):
        await self.error(401, token="")
        await self.error(415, content=b"text/plain")
        await self.error(413, items=[{"id": "q", "text": "x" * 33000}])
        item = {"id": "q", "text": "test"}
        for invalid in ([], [item]*9, [item, item], [{"id": "q", "text": " "}],
                        [dict(item, text="a"*1025)], [dict(item, user_id=1)]):
            await self.error(422, items=invalid)
        self.assertEqual(self.runtime.embeddings.busy, 0)

    async def test_probes_and_missing_token(self):
        os.environ.pop("AI_SERVICE_TOKEN")
        with self.assertRaises(RuntimeError):
            main.Runtime()
        self.runtime.model = None
        self.runtime.embeddings.ready = False
        with patch.object(main, "MiniLM", side_effect=ValueError("secret_content")):
            with self.assertLogs(main.log, level="ERROR") as logs:
                await self.runtime.load()
        self.assertNotIn("secret_content", str(logs.output))
        self.assertEqual(await main.health(), {"status": "ok"})
        response = Response()
        await main.ready(response)
        self.assertEqual(response.status_code, 503)
        await self.error(503)

    async def test_rate_limit(self):
        self.runtime.embeddings.rpm = 1
        result = await main.embeddings(self.request())
        self.assertEqual(result["items"][0]["id"], "q")
        await self.error(429)

    async def test_readiness_matrix(self):
        generation = self.runtime.generation
        for embedding, enabled, provider, status, code in (
            (True, False, False, "ready", 200),
            (True, True, True, "ready", 200),
            (True, True, False, "degraded", 200),
            (False, True, True, "degraded", 200),
            (False, True, False, "unavailable", 503),
            (False, False, True, "unavailable", 503),
        ):
            with self.subTest(status=status, embedding=embedding, provider=provider):
                self.runtime.embeddings.ready = embedding
                generation.enabled = enabled
                generation.ready = provider
                response = Response()
                self.assertEqual(await main.ready(response), {
                    "embeddings": embedding, "generation": enabled and provider,
                    "disabled": [] if enabled else ["generation"], "status": status,
                })
                self.assertEqual(response.status_code, code)

    async def test_disabled_embeddings_skip_model_load(self):
        self.runtime.embeddings.enabled = False
        with patch.object(main, "MiniLM") as model:
            await self.runtime.load()
        model.assert_not_called()
        response = Response()
        result = await main.ready(response)
        self.assertEqual(result["disabled"], ["embeddings", "generation"])
        self.assertEqual(response.status_code, 503)
        await self.error(503)

    async def generation_call(self, token=None, delay=0):
        async with self.runtime.generation.admit(self.request(token=token)):
            await asyncio.sleep(delay)

    async def test_generation_auth_and_independence(self):
        self.runtime.model = None
        self.runtime.embeddings.ready = False
        generation = self.runtime.generation
        generation.enabled = True
        with self.assertRaises(HTTPException) as denied:
            await self.generation_call(token="invalid")
        self.assertEqual(denied.exception.status_code, 401)
        with self.assertRaises(HTTPException) as unavailable:
            await self.generation_call()
        self.assertEqual(unavailable.exception.status_code, 503)
        generation.ready = True
        await self.generation_call()
        await self.error(503)
        self.assertEqual(len(generation.requests), 1)

    async def test_separate_slots_and_rate_limits(self):
        generation = self.runtime.generation
        generation.enabled = generation.ready = True
        generation.limit = 1
        generation.rpm = 2
        async with generation.admit(self.request()):
            with self.assertRaises(HTTPException) as busy:
                await self.generation_call()
            self.assertEqual(busy.exception.status_code, 429)
            await main.embeddings(self.request())
        async with self.runtime.embeddings.admit(self.request()):
            await self.generation_call()
        with self.assertRaises(HTTPException) as limited:
            await self.generation_call()
        self.assertEqual(limited.exception.status_code, 429)
        await main.embeddings(self.request())

    async def test_generation_deadline_releases_async_slot(self):
        generation = self.runtime.generation
        generation.enabled = generation.ready = True
        generation.timeout = .01
        with self.assertRaises(HTTPException) as timed_out:
            await self.generation_call(delay=1)
        self.assertEqual(timed_out.exception.status_code, 504)
        self.assertEqual(generation.busy, 0)
        self.assertEqual(self.runtime.embeddings.timeout, 1)

    def test_legacy_limits_only_affect_embeddings(self):
        os.environ.update(AI_TIMEOUT_MS="250", AI_CONCURRENCY="2", AI_REQUESTS_PER_MINUTE="90",
                          AI_EMBEDDING_REQUESTS_PER_MINUTE="80", AI_GENERATION_TIMEOUT_MS="4000")
        runtime = main.Runtime()
        self.addCleanup(runtime.embedding_pool.shutdown)
        self.assertEqual(runtime.embeddings.timeout, .25)
        self.assertEqual(runtime.embeddings.limit, 2)
        self.assertEqual(runtime.embeddings.rpm, 80)
        self.assertEqual(runtime.generation.timeout, 4)
        self.assertEqual(runtime.generation.limit, 3)
        self.assertEqual(runtime.generation.rpm, 20)

    async def test_timeout_does_not_release_native_work(self):
        self.runtime.embeddings.timeout = .03
        blocker = threading.Event()
        try:
            with patch.object(self.runtime.model, "embed", side_effect=lambda _: blocker.wait(2)):
                await self.error(504)
                await self.error(429)
        finally:
            blocker.set()
        for _ in range(100):
            if self.runtime.embeddings.busy == 0:
                break
            await asyncio.sleep(.01)
        self.assertEqual(self.runtime.embeddings.busy, 0)

    async def test_cancelled_request_keeps_slot_until_worker_finishes(self):
        started = asyncio.Event()
        loop = asyncio.get_running_loop()
        finish = threading.Event()

        def embed(_):
            loop.call_soon_threadsafe(started.set)
            finish.wait(2)
            raise ValueError("late failure")

        with patch.object(self.runtime.model, "embed", side_effect=embed):
            task = asyncio.create_task(main.embeddings(self.request()))
            try:
                await asyncio.wait_for(started.wait(), timeout=1)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                await self.error(429)
            finally:
                finish.set()
        async with asyncio.timeout(1):
            while self.runtime.embeddings.busy:
                await asyncio.sleep(.005)
        await main.embeddings(self.request())
        self.assertEqual(self.runtime.embeddings.busy, 0)

    async def test_sanitized_failure(self):
        with patch.object(self.runtime.model, "embed", side_effect=ValueError("secret_content")):
            with self.assertLogs(main.log, level="ERROR") as logs:
                await self.error(503)
        self.assertNotIn("secret_content", str(logs.output))
        self.assertEqual(self.runtime.embeddings.busy, 0)
        with patch.object(self.runtime.model, "embed", side_effect=PassageTooLong):
            await self.error(422)
        self.assertEqual(self.runtime.embeddings.busy, 0)

    def test_cache_and_batching(self):
        with patch("embeddings.verify"), \
             patch("onnxruntime.InferenceSession"), patch("tokenizers.Tokenizer"), \
             patch.object(MiniLM, "_encode", side_effect=lambda texts: np.ones((len(texts), 384))) as encode:
            model = MiniLM(1, 2, 60)
            encode.reset_mock()
            model.embed(["x", "y", "x"])
            encode.assert_called_once_with(["x", "y"])
            model.embed(["x"])
            self.assertEqual(encode.call_count, 1)
            model.embed(["edited"])
            self.assertEqual(len(model.cache), 2)
            with patch("embeddings.REVISION", "new"):
                model.embed(["edited"])
            with patch("embeddings.monotonic", return_value=float("inf")):
                model.embed(["edited"])
            self.assertEqual(encode.call_count, 4)

    def test_reject_corrupt_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tokenizer.json"
            path.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                artifacts.verify(path, path.name)
            with patch.dict(artifacts.FILES, {path.name: hashlib.sha256(b"bad").hexdigest()}):
                artifacts.verify(path, path.name)


if __name__ == "__main__":
    unittest.main()
