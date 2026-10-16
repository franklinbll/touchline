import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("FOOTBALL_DATA_API_KEY")

url = "https://api.football-data.org/v4/competitions/PL/matches"

response = requests.get(
    url,
    headers={"X-Auth-Token": api_key},
    params={"status": "FINISHED"},
    timeout=15
)

response.raise_for_status()

data = response.json()

import json

print(json.dumps(data["matches"][-1], indent=4))

for match in data["matches"][-5:]:
    print(
        match["homeTeam"]["name"],
        "vs",
        match["awayTeam"]["name"]
    )

    print("Score:", match["score"]["fullTime"])
    print("Match ID:", match["id"])
    print()