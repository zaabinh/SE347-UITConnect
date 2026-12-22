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
        self.addCleanup(self.runtime.pool.shutdown)
        self.runtime.model = Fake()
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
        self.assertEqual(self.runtime.busy, 0)

    async def test_probes_and_missing_token(self):
        os.environ.pop("AI_SERVICE_TOKEN")
        with self.assertRaises(RuntimeError):
            main.Runtime()
        self.runtime.model = None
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
        self.runtime.rpm = 1
        result = await main.embeddings(self.request())
        self.assertEqual(result["items"][0]["id"], "q")
        await self.error(429)

    async def test_timeout_does_not_release_native_work(self):
        self.runtime.timeout = .03
        blocker = threading.Event()
        try:
            with patch.object(self.runtime.model, "embed", side_effect=lambda _: blocker.wait(2)):
                await self.error(504)
                await self.error(429)
        finally:
            blocker.set()
        for _ in range(100):
            if self.runtime.busy == 0:
                break
            await asyncio.sleep(.01)
        self.assertEqual(self.runtime.busy, 0)

    async def test_sanitized_failure(self):
        with patch.object(self.runtime.model, "embed", side_effect=ValueError("secret_content")):
            with self.assertLogs(main.log, level="ERROR") as logs:
                await self.error(503)
        self.assertNotIn("secret_content", str(logs.output))
        with patch.object(self.runtime.model, "embed", side_effect=PassageTooLong):
            await self.error(422)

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
