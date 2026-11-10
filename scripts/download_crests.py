
import os
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

# Paths relative to the project root
ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "frontend" / "public" / "crests"

load_dotenv(ROOT / ".env")

API_KEY = os.getenv("FOOTBALL_DATA_API_KEY")

if not API_KEY:
    raise RuntimeError("FOOTBALL_DATA_API_KEY is missing from .env")

OUTPUT.mkdir(parents=True, exist_ok=True)

url = "https://api.football-data.org/v4/competitions/PL/teams"

response = requests.get(
    url,
    headers={"X-Auth-Token": API_KEY},
    params={"season": 2026},
    timeout=30,
)
response.raise_for_status()

teams = response.json()["teams"]

if len(teams) != 20:
    raise RuntimeError(
        f"Expected 20 Premier League teams, received {len(teams)}"
    )

for team in teams:
    team_id = team["id"]
    name = team["name"]
    crest_url = team.get("crest")

    if not crest_url:
        print(f"Skipping {name}: no crest URL")
        continue

    parsed = urlparse(crest_url)
    if parsed.scheme != "https" or not parsed.hostname:
        print(f"Skipping {name}: invalid crest URL")
        continue

    extension = Path(parsed.path).suffix.lower()

    if extension not in (".svg", ".png"):
        print(f"Skipping {name}: unsupported format {extension}")
        continue

    filename = OUTPUT / f"{team_id}{extension}"

    image_response = requests.get(crest_url, timeout=30)
    image_response.raise_for_status()

    content_type = image_response.headers.get(
        "Content-Type", ""
    ).lower()

    expected_type = (
        "image/svg+xml" if extension == ".svg" else "image/png"
    )

    if expected_type not in content_type:
        print(f"Skipping {name}: unexpected content type")
        continue

    filename.write_bytes(image_response.content)

    print(f"Downloaded: {name} -> {filename.name}")

print("Finished downloading club crests.")
