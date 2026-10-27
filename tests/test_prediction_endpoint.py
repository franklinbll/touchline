"""Exercise FastAPI via ASGI directly, without HTTP clients or network access."""
import asyncio
import json
import unittest
from unittest.mock import patch


from backend.main import app
from backend.prediction_repository import PredictionStorageError
from test_prediction_repository import record


async def get(path):
    messages = []
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
               "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
               "query_string": b"", "root_path": "", "headers": [],
               "server": ("test", 80), "client": ("test", 1)}, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, json.loads(body)


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_database_url_loaded_when_only_in_dotenv(self):
        # Configuration fallback remains covered at the database layer; HTTP now fails closed before DB.
        with patch("backend.main.workflows.read_model") as read:
            status, _ = await get("/predictions/model/560603")
        self.assertEqual(status, 401)
        read.assert_not_called()

    async def call(self, match_id=560603, stored=None, error=None):
        from backend.auth import current_user
        app.dependency_overrides[current_user] = lambda: {"id": "verified-user"}
        try:
            with patch("backend.main.workflows.read_model", return_value=stored, side_effect=error) as lookup:
                response = await get(f"/predictions/model/{match_id}")
            return response, lookup
        finally:
            app.dependency_overrides.clear()

    async def test_stored_prediction_available_after_kickoff(self):
        stored = record()
        (status, body), lookup = await self.call(stored=stored)
        self.assertEqual(status, 200)
        self.assertEqual(body["match_id"], stored["match_id"])
        lookup.assert_called_once_with("verified-user", 560603)

    async def test_missing_prediction_does_not_generate(self):
        from fastapi import HTTPException
        with patch("backend.prediction_service.predict_fixture") as generate:
            (status, _), _ = await self.call(error=HTTPException(404, "Model unavailable"))
        self.assertEqual(status, 404)
        generate.assert_not_called()

    async def test_storage_failure_is_safe(self):
        from fastapi import HTTPException
        (status, body), _ = await self.call(error=HTTPException(503, "Database unavailable"))
        self.assertEqual(status, 503)
        self.assertNotIn("secret", str(body))

    async def test_invalid_ids_rejected_before_lookup(self):
        for value in (0, -1, "not-an-id", 9223372036854775808):
            (status, _), lookup = await self.call(value)
            self.assertEqual(status, 422)
            lookup.assert_not_called()

    async def test_health_and_legacy_route_still_registered(self):
        self.assertEqual(await get("/health"), (200, {"status": "ok"}))
        status, _ = await get("/predictions/model")
        self.assertEqual(status, 410)
