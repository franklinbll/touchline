import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("FOOTBALL_DATA_API_KEY")

if not api_key:
    raise RuntimeError("Missing FOOTBALL_DATA_API_KEY in .env")

url = "https://api.football-data.org/v4/competitions/PL/matches"

headers = {
    "X-Auth-Token": api_key
}

response = requests.get(
    url,
    headers=headers,
    params={"status": "SCHEDULED"},
    timeout=15
)

response.raise_for_status()

data = response.json()

print("Scheduled Premier League matches:")

for match in data["matches"][:10]:
    print(
        match["utcDate"],
        "|",
        match["homeTeam"]["name"],
        "vs",
        match["awayTeam"]["name"],
        "| Match ID:",
        match["id"]
    )