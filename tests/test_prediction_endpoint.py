"""Exercise FastAPI via ASGI directly, without HTTP clients or network access."""
import asyncio
from datetime import datetime
import json
import unittest
from unittest.mock import patch

import requests

from backend.main import app
from backend.feature_engineering import FEATURE_COLUMNS
from test_historical_data import OBSERVED
from test_prediction_diagnostic import payload_for_target, fake_model
from test_new_teams import coventry_payload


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
    async def call(self, match_id=560603, payload=None, api_error=None, model_error=None, key="mock-only"):
        home, away = fake_model(1.5), fake_model(0.8)
        with patch("os.getenv", return_value=key), \
                patch("backend.prediction_service.datetime", wraps=datetime) as clock, \
                patch("backend.historical_data.datetime", wraps=datetime) as history_clock, \
                patch("backend.prediction_service.load_models", return_value=(home, away, list(FEATURE_COLUMNS)), side_effect=model_error), \
                patch("backend.prediction_service.requests.get") as request:
            clock.now.return_value = history_clock.now.return_value = OBSERVED
            request.side_effect = api_error
            request.return_value.json.return_value = payload_for_target() if payload is None else payload
            response = await get(f"/predictions/model/{match_id}")
        return response, home, request

    async def test_success_generic_fixture_and_json_contract(self):
        for match_id in (560603, 2):
            (status, body), home, request = await self.call(match_id)
            self.assertEqual(status, 200, body)
            self.assertEqual(body["fixture_id"], match_id)
            self.assertEqual(body["expected_home_goals"], 1.5)
            self.assertEqual(body["expected_away_goals"], 0.8)
            self.assertAlmostEqual(sum(body[k] for k in ("home_win_probability", "draw_probability", "away_win_probability")), 1)
            self.assertEqual(list(home.predict.call_args.args[0].columns), list(FEATURE_COLUMNS))
            self.assertIn("kickoff", body)
            self.assertIn("home_team", body)
            request.assert_called_once()

    async def test_invalid_ids_rejected_before_fetch(self):
        for value in (0, -1, "not-an-id"):
            (status, _), home, request = await self.call(value)
            self.assertEqual(status, 422)
            home.predict.assert_not_called()
            request.assert_not_called()

    async def test_missing_fixture(self):
        (status, body), home, _ = await self.call(999999)
        self.assertEqual(status, 404)
        self.assertEqual(body["detail"]["code"], "fixture_not_found")
        home.predict.assert_not_called()

    async def test_past_and_postponed_rejected(self):
        for mode in ("past", "postponed"):
            payload = payload_for_target()
            target = next(row for row in payload["matches"] if row["id"] == 560603)
            if mode == "past":
                target["utcDate"] = OBSERVED.isoformat()
            else:
                target["status"] = "POSTPONED"
            (status, _), home, _ = await self.call(payload=payload)
            self.assertEqual(status, 409)
            home.predict.assert_not_called()

    async def test_model_failure_and_missing_key(self):
        for options in ({"model_error": FileNotFoundError("private path")}, {"key": None}):
            (status, body), home, request = await self.call(**options)
            self.assertEqual(status, 503)
            self.assertNotIn("private path", str(body))
            home.predict.assert_not_called()
            request.assert_not_called()

    async def test_upstream_failure_or_invalid_schedule(self):
        for options in ({"api_error": requests.ConnectionError("sensitive headers")},
                        {"payload": {"matches": [], "resultSet": {"count": 0}}}):
            (status, body), home, _ = await self.call(**options)
            self.assertEqual(status, 502)
            self.assertNotIn("sensitive headers", str(body))
            home.predict.assert_not_called()

    async def test_new_club_insufficient_history(self):
        (status, body), home, _ = await self.call(match_id=1, payload=coventry_payload())
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"]["code"], "insufficient_history")
        self.assertIn("AwayLast5Points", body["detail"]["message"])
        home.predict.assert_not_called()

    async def test_health_and_legacy_route_still_registered(self):
        self.assertEqual(await get("/health"), (200, {"status": "ok"}))
        with patch("backend.main.joblib.load", side_effect=FileNotFoundError):
            status, body = await get("/predictions/model")
        self.assertEqual(status, 503)
        self.assertEqual(body["detail"], "Legacy prediction models unavailable")
