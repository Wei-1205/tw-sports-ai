from __future__ import annotations

import os
from typing import Any
import requests

ODDS_API_KEY = os.getenv("ODDS_API_KEY", "").strip()
FOOTBALL_DATA_KEY = os.getenv("FOOTBALL_DATA_KEY", "").strip()
THESPORTSDB_KEY = os.getenv("THESPORTSDB_KEY", "123").strip()


def fetch_odds_api_events(sport_key: str, regions: str = "eu", markets: str = "h2h,totals") -> list[dict[str, Any]]:
    """免費額度省著用：預設只抓單一 region 與核心 markets，降低點數消耗。"""
    if not ODDS_API_KEY:
        return []
    url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds/"
    params = {
        "apiKey": ODDS_API_KEY,
        "regions": regions,
        "markets": markets,
        "oddsFormat": "decimal",
    }
    try:
        r = requests.get(url, params=params, timeout=15)
        if r.status_code == 200:
            return r.json()
    except requests.RequestException:
        pass
    return []


def fetch_football_data_matches(competition: str = "PL") -> list[dict[str, Any]]:
    """足球免費備援：抓賽程與狀態（需免費註冊 token）。"""
    if not FOOTBALL_DATA_KEY:
        return []
    url = f"https://api.football-data.org/v4/competitions/{competition}/matches"
    headers = {"X-Auth-Token": FOOTBALL_DATA_KEY}
    try:
        r = requests.get(url, headers=headers, timeout=15)
        if r.status_code == 200:
            return r.json().get("matches", [])
    except requests.RequestException:
        pass
    return []


def search_sportsdb_team(team_name: str) -> dict[str, Any] | None:
    """多球種免費原型查詢（使用公開測試 key 123，僅作輔助）。"""
    url = f"https://www.thesportsdb.com/api/v1/json/{THESPORTSDB_KEY}/searchteams.php"
    try:
        r = requests.get(url, params={"t": team_name}, timeout=10)
        if r.status_code == 200:
            teams = r.json().get("teams") or []
            return teams[0] if teams else None
    except requests.RequestException:
        pass
    return None
