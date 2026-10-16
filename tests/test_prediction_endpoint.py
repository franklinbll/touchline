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
        from backend.database import ENV_PATH
        # Run the real endpoint/repository/connection path, mocking only config
        # loading and the driver. No local .env or live database is accessed.
        with patch.dict("os.environ", {}, clear=True), \
                patch("backend.database.load_dotenv") as loader, \
                patch("backend.database.psycopg.connect") as connect:
            def load_config(*args, **kwargs):
                import os
                os.environ["DATABASE_URL"] = "postgresql://mock:fake@invalid/test"
            loader.side_effect = load_config
            cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = None
            status, body = await get("/predictions/model/560603")
            self.assertEqual(status, 404)
            self.assertEqual(body["detail"]["code"], "prediction_not_available")
            loader.assert_called_once_with(ENV_PATH, override=False)
            connect.assert_called_once_with("postgresql://mock:fake@invalid/test", connect_timeout=10)
            self.assertEqual(cursor.execute.call_args.args[1], (560603,))

    async def call(self, match_id=560603, stored=None, error=None):
        with patch("backend.main.get_prediction", return_value=stored, side_effect=error) as lookup, \
                patch("backend.prediction_service.predict_fixture") as generate, \
                patch("requests.get") as request, \
                patch("backend.main.joblib.load") as models:
            response = await get(f"/predictions/model/{match_id}")
            generate.assert_not_called()
            request.assert_not_called()
            models.assert_not_called()
        return response, lookup

    async def test_stored_prediction_available_after_kickoff(self):
        stored = record()
        (status, body), lookup = await self.call(stored=stored)
        self.assertEqual(status, 200)
        self.assertEqual(body["match_id"], stored["match_id"])
        self.assertEqual(body["model_version"], stored["model_version"])
        self.assertEqual(body["home_win_probability"], 0.4)
        self.assertEqual(body["home_expected_goals"], 1.2)
        self.assertEqual(body["kickoff_at"], "2020-01-02T00:00:00+00:00")
        self.assertIn("generated_at", body)
        lookup.assert_called_once_with(560603)

    async def test_missing_prediction_does_not_generate(self):
        (status, body), _ = await self.call()
        self.assertEqual(status, 404)
        self.assertEqual(body["detail"]["code"], "prediction_not_available")

    async def test_storage_failure_is_safe(self):
        (status, body), _ = await self.call(error=PredictionStorageError("secret"))
        self.assertEqual(status, 503)
        self.assertEqual(body["detail"]["code"], "prediction_storage_unavailable")
        self.assertNotIn("secret", str(body))

    async def test_invalid_ids_rejected_before_lookup(self):
        for value in (0, -1, "not-an-id", 9223372036854775808):
            (status, _), lookup = await self.call(value)
            self.assertEqual(status, 422)
            lookup.assert_not_called()

    async def test_health_and_legacy_route_still_registered(self):
        self.assertEqual(await get("/health"), (200, {"status": "ok"}))
        with patch("backend.main.joblib.load", side_effect=FileNotFoundError):
            status, body = await get("/predictions/model")
        self.assertEqual(status, 503)
        self.assertEqual(body["detail"], "Legacy prediction models unavailable")
