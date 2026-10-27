"""Verify access tokens with the configured Supabase Auth server, never decode-and-trust."""
import base64
import json
import os
from urllib.parse import urlparse
from uuid import UUID
import requests
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from backend.database import ENV_PATH

bearer = HTTPBearer(auto_error=False)


def public_config():
    load_dotenv(ENV_PATH, override=False)
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY", "")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.path:
        raise HTTPException(503, "Set SUPABASE_URL to your HTTPS project URL")
    safe = key.startswith("sb_publishable_")
    if not safe:
        try:
            payload = key.split(".")[1]
            safe = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("role") == "anon"
        except Exception:
            safe = False
    # Configuration inspection only; Supabase verifies user JWTs below.
    if not safe:
        raise HTTPException(503, "Set a Supabase publishable or anon key; privileged keys are forbidden")
    return {"supabase_url": url, "supabase_key": key}


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})
    config = public_config()
    try:
        response = requests.get(config["supabase_url"] + "/auth/v1/user", headers={
            "apikey": config["supabase_key"], "Authorization": "Bearer " + credentials.credentials,
        }, timeout=10)
        if response.status_code in (401, 403):
            raise HTTPException(401, "Session expired or invalid; sign in again")
        response.raise_for_status()
        user = response.json()
        identity = str(UUID(user["id"]))
        if user.get("is_anonymous") or user.get("role") != "authenticated":
            raise HTTPException(401, "An authenticated account is required")
        return {"id": identity, "email": user.get("email", "")}
    except HTTPException:
        raise
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Authentication service unavailable") from None
