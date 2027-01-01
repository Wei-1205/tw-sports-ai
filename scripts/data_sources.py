"""免費體育 API 資料層（GitHub 獨立分析用）。

只連官方/知名公開安全來源：
- ESPN 公開 API（site.api.espn.com / site.web.api.espn.com 搜尋）
- TheSportsDB（免費 key 123 或 THESPORTSDB_KEY 環境變數）
- NHL 官方 Web API（api-web.nhle.com）
- MLB Stats API（statsapi.mlb.com）
- OpenLigaDB（api.openligadb.de，德國足球）
- football-data.org：只讀環境變數 FOOTBALL_DATA_KEY，沒設定自動跳過，
  token 永遠不寫進 repo。

原則：查到真實數字才引用；配對信心不足誠實標資料不足，不亂配、不編造；
每個請求有 timeout 與快取，失敗不阻塞整批；遵守速率（同 URL 只抓一次）。
"""
from __future__ import annotations

import json
import os
import time
import re
import unicodedata
import urllib.parse
import urllib.request
from typing import Any

FOOTBALL_DATA_KEY = os.getenv("FOOTBALL_DATA_KEY", "").strip()
THESPORTSDB_KEY = os.getenv("THESPORTSDB_KEY", "123").strip() or "123"
USER_AGENT = "tw-sports-ai/1.0 (personal analysis; free public APIs)"
TIMEOUT = 8
_cache: dict[str, Any] = {}
_CACHE_PATH = os.path.join("data", "api_cache.json")
_CACHE_TTL = 6 * 3600  # 6 小時內重用，減少免費 API 速率壓力
_disk_cache: dict[str, Any] = {}
try:
    with open(_CACHE_PATH, encoding="utf-8") as _f:
        _disk_cache = json.load(_f)
except Exception:
    _disk_cache = {}


def save_cache() -> None:
    try:
        os.makedirs("data", exist_ok=True)
        cutoff = time.time() - 7 * 86400
        pruned = {k: v for k, v in _disk_cache.items()
                  if isinstance(v, dict) and v.get("ts", 0) > cutoff}
        with open(_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(pruned, f, ensure_ascii=False)
    except Exception:
        pass

SPORT_EN = {"足球": "soccer", "五人制足球": "soccer", "籃球": "basketball",
            "冰球": "hockey", "棒球": "baseball", "美式足球": "football",
            "網球": "tennis", "排球": "volleyball", "飛鏢": "darts"}
TSDB_SPORT = {"足球": "Soccer", "五人制足球": "Soccer", "籃球": "Basketball",
              "冰球": "Ice Hockey", "棒球": "Baseball", "美式足球": "American Football",
              "網球": "Tennis", "排球": "Volleyball", "飛鏢": "Darts"}

# 常見隊名對照（台灣運彩中文名 -> 英文名），主要聯賽 + 亞洲常見隊伍。
# 只作配對線索，查 API 時仍驗證名稱相似度，配不到就標資料不足。
TEAM_EN: dict[str, str] = {
    # NBA
    "亞特蘭大老鷹": "Atlanta Hawks", "波士頓塞爾提克": "Boston Celtics",
    "布魯克林籃網": "Brooklyn Nets", "夏洛特黃蜂": "Charlotte Hornets",
    "芝加哥公牛": "Chicago Bulls", "克里夫蘭騎士": "Cleveland Cavaliers",
    "達拉斯獨行俠": "Dallas Mavericks", "丹佛金塊": "Denver Nuggets",
    "底特律活塞": "Detroit Pistons", "金州勇士": "Golden State Warriors",
    "休士頓火箭": "Houston Rockets", "印第安納溜馬": "Indiana Pacers",
    "洛杉磯快艇": "LA Clippers", "洛杉磯湖人": "Los Angeles Lakers",
    "曼菲斯灰熊": "Memphis Grizzlies", "邁阿密熱火": "Miami Heat",
    "密爾瓦基公鹿": "Milwaukee Bucks", "明尼蘇達灰狼": "Minnesota Timberwolves",
    "紐奧良鵜鶘": "New Orleans Pelicans", "紐約尼克": "New York Knicks",
    "奧克拉荷馬雷霆": "Oklahoma City Thunder", "奧蘭多魔術": "Orlando Magic",
    "費城76人": "Philadelphia 76ers", "鳳凰城太陽": "Phoenix Suns",
    "波特蘭拓荒者": "Portland Trail Blazers", "沙加緬度國王": "Sacramento Kings",
    "聖安東尼奧馬刺": "San Antonio Spurs", "多倫多暴龍": "Toronto Raptors",
    "猶他爵士": "Utah Jazz", "華盛頓巫師": "Washington Wizards",
    # NHL
    "波士頓棕熊": "Boston Bruins", "紐約遊騎兵": "New York Rangers",
    "多倫多楓葉": "Toronto Maple Leafs", "蒙特婁加拿大人": "Montreal Canadiens",
    "芝加哥黑鷹": "Chicago Blackhawks", "底特律紅翼": "Detroit Red Wings",
    "洛杉磯國王": "Los Angeles Kings", "聖荷西鯊魚": "San Jose Sharks",
    "溫尼伯噴射機": "Winnipeg Jets", "卡加利火焰": "Calgary Flames",
    "愛德蒙頓油人": "Edmonton Oilers", "溫哥華加人": "Vancouver Canucks",
    "科羅拉多雪崩": "Colorado Avalanche", "達拉斯星辰": "Dallas Stars",
    "坦帕灣閃電": "Tampa Bay Lightning", "佛羅里達美洲豹": "Florida Panthers",
    "匹茲堡企鵝": "Pittsburgh Penguins", "華盛頓首都": "Washington Capitals",
    "紐約島人": "New York Islanders", "紐澤西魔鬼": "New Jersey Devils",
    "費城飛人": "Philadelphia Flyers", "水牛城軍刀": "Buffalo Sabres",
    "渥太華參議員": "Ottawa Senators", "明尼蘇達荒野": "Minnesota Wild",
    "聖路易藍調": "St. Louis Blues", "納什維爾掠奪者": "Nashville Predators",
    "亞利桑那郊狼": "Arizona Coyotes", "猶他猛獁": "Utah Mammoth",
    "卡羅萊納颶風": "Carolina Hurricanes", "哥倫布藍衣": "Columbus Blue Jackets",
    "安納罕鴨": "Anaheim Ducks", "西雅圖海怪": "Seattle Kraken",
    "拉斯維加斯黃金騎士": "Vegas Golden Knights",
    # MLB
    "紐約洋基": "New York Yankees", "波士頓紅襪": "Boston Red Sox",
    "洛杉磯道奇": "Los Angeles Dodgers", "舊金山巨人": "San Francisco Giants",
    "芝加哥小熊": "Chicago Cubs", "聖路易紅雀": "St. Louis Cardinals",
    "休士頓太空人": "Houston Astros", "亞特蘭大勇士": "Atlanta Braves",
    "紐約大都會": "New York Mets", "費城費城人": "Philadelphia Phillies",
    "聖地牙哥教士": "San Diego Padres", "西雅圖水手": "Seattle Mariners",
    "多倫多藍鳥": "Toronto Blue Jays", "坦帕灣光芒": "Tampa Bay Rays",
    "克里夫蘭守護者": "Cleveland Guardians", "明尼蘇達雙城": "Minnesota Twins",
    "密爾瓦基釀酒人": "Milwaukee Brewers", "辛辛那提紅人": "Cincinnati Reds",
    "匹茲堡海盜": "Pittsburgh Pirates", "亞利桑那響尾蛇": "Arizona Diamondbacks",
    "科羅拉多洛磯": "Colorado Rockies", "邁阿密馬林魚": "Miami Marlins",
    "華盛頓國民": "Washington Nationals", "巴爾的摩金鶯": "Baltimore Orioles",
    "底特律老虎": "Detroit Tigers", "堪薩斯皇家": "Kansas City Royals",
    "芝加哥白襪": "Chicago White Sox", "德州遊騎兵": "Texas Rangers",
    "洛杉磯天使": "Los Angeles Angels", "奧克蘭運動家": "Athletics",
    # 足球五大聯賽常見
    "兵工廠": "Arsenal", "阿森納": "Arsenal", "曼城": "Manchester City",
    "曼聯": "Manchester United", "利物浦": "Liverpool", "切爾西": "Chelsea",
    "熱刺": "Tottenham Hotspur", "托特納姆熱刺": "Tottenham Hotspur",
    "紐卡索聯": "Newcastle United", "阿斯頓維拉": "Aston Villa",
    "布萊頓": "Brighton", "西漢姆聯": "West Ham United",
    "皇家馬德里": "Real Madrid", "巴塞隆納": "Barcelona", "馬德里競技": "Atletico Madrid",
    "拜仁慕尼黑": "Bayern Munich", "多特蒙德": "Borussia Dortmund",
    "萊比錫紅牛": "RB Leipzig", "勒沃庫森": "Bayer Leverkusen",
    "國際米蘭": "Inter Milan", "AC米蘭": "AC Milan", "尤文圖斯": "Juventus",
    "拿坡里": "Napoli", "羅馬": "AS Roma", "拉齊奧": "Lazio",
    "巴黎聖日耳曼": "Paris Saint-Germain", "馬賽": "Marseille", "摩納哥": "Monaco",
    # 亞洲足球/籃球常見（香港、台灣、日本、韓國、澳洲）
    "傑志": "Kitchee", "理文": "Lee Man", "東方": "Eastern SC", "北區": "North District",
    "南華": "South China", "大埔": "Tai Po", "冠忠南區": "Southern District",
    "台北競技": "AC Taipei", "台中磐石": "Taichung Rock", "新北航源FC": "Hang Yuen",
    "銘傳大學": "Ming Chuan University", "澳門賓菲加": "Benfica Macau",
    "澳科精英": "CPK", "青鋒": "Qingfeng", "加義": "Ka I",
    "秋田北部喜悅": "Akita Northern Happinets", "川崎雷霆勇者": "Kawasaki Brave Thunders",
    "群馬雷鶴": "Gunma Crane Thunders", "東京電擊": "Alvark Tokyo",
    "首爾SK騎士": "Seoul SK Knights", "蔚山現代太陽神": "Ulsan Hyundai Mobis Phoebus",
    "伯斯野貓": "Perth Wildcats", "塔斯馬尼亞跳蟻": "Tasmania JackJumpers",
    "雪梨國王": "Sydney Kings", "墨爾本聯隊": "Melbourne United",
    "布里斯本子彈": "Brisbane Bullets", "紐西蘭破壞者": "New Zealand Breakers",
    "川崎前鋒": "Kawasaki Frontale", "橫濱水手": "Yokohama F. Marinos",
    "浦和紅鑽": "Urawa Red Diamonds", "全北現代": "Jeonbuk Hyundai Motors",
    "蔚山現代": "Ulsan Hyundai", "上海海港": "Shanghai Port",
    "山東泰山": "Shandong Taishan", "北京國安": "Beijing Guoan",
}


def http_get_json(url: str, headers: dict | None = None) -> Any | None:
    if url in _cache:
        return _cache[url]
    hit = _disk_cache.get(url)
    if isinstance(hit, dict) and time.time() - hit.get("ts", 0) < _CACHE_TTL:
        _cache[url] = hit.get("data")
        return _cache[url]
    data = None
    for attempt in range(3):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            break
        except Exception:
            if attempt < 1:
                time.sleep(1.5)
                continue
            break
    if "thesportsdb.com" in url:
        time.sleep(0.4)  # 免費 key 速率保護
    _cache[url] = data
    if data is not None and len(json.dumps(data)) < 60000:
        _disk_cache[url] = {"ts": time.time(), "data": data}
    return data


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    drop = {"fc", "sc", "cf", "afc", "the", "club", "team", "u17", "u18", "u20", "u21", "u23"}
    return " ".join(w for w in s.split() if w not in drop)


def name_similar(a: str, b: str) -> bool:
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return False
    if na == nb or f" {na} " in f" {nb} " or f" {nb} " in f" {na} ":
        return True
    ta, tb = set(na.split()), set(nb.split())
    return len(ta & tb) >= 1 and len(ta & tb) / max(1, min(len(ta), len(tb))) >= 0.5


def is_youth(zh: str) -> bool:
    return bool(re.search(r"U1[5-9]|U2[0-3]|青年|預備隊|B隊", str(zh or ""), re.I))


def english_name(m: dict, side: str) -> tuple[str, str]:
    """回傳 (英文名, 來源說明)。優先清單欄位，其次對照表，其次空間 reasoning 線索。"""
    zh = str(m.get(f"{side}_team") or "")
    direct = str(m.get(f"{side}_team_en") or "").strip()
    if direct:
        return direct, "清單英文名欄位"
    base = re.sub(r"U1[5-9]|U2[0-3]|青年隊.*$|\(女\)|（女）", "", zh).strip()
    if zh in TEAM_EN:
        return TEAM_EN[zh], "隊名對照表"
    if base in TEAM_EN and not is_youth(zh):
        return TEAM_EN[base], "隊名對照表"
    pred = m.get("prediction") or {}
    text = str(pred.get("reasoning") or "")
    # 空間 reasoning 常寫：以英文名「Away／Home」查 ESPN
    mm = re.search(r"英文名「([^／」]+)／([^」]+)」", text)
    if mm:
        return (mm.group(1) if side == "away" else mm.group(2)).strip(), "空間查證紀錄英文名"
    # "Away vs Home" / "Away at Home" 線索（只取像隊名的片段）
    mm = re.search(r"([A-Z][A-Za-z0-9 .'\-]{2,40}?)\s+(?:vs\.?|at)\s+([A-Z][A-Za-z0-9 .'\-]{2,40}?)(?:\s+Prediction|\s+prediction|[,，。；;]|$)", text)
    if mm:
        cand = (mm.group(1) if side == "away" else mm.group(2)).strip()
        bad = ("Prediction", "ESPN", "TheSportsDB", "API", "January", "February")
        if cand and not any(b in cand for b in bad) and len(cand.split()) <= 5:
            return cand, "空間理由英文名線索"
    return "", ""


def summarize_results(results: list[dict], team_en: str) -> dict | None:
    """results: [{date, home, away, home_score, away_score}] 已完賽，舊到新。"""
    mine = []
    for r in results:
        try:
            hs, as_ = float(r["home_score"]), float(r["away_score"])
        except (TypeError, ValueError, KeyError):
            continue
        if name_similar(team_en, r.get("home", "")):
            mine.append((r.get("date", ""), hs, as_, True))
        elif name_similar(team_en, r.get("away", "")):
            mine.append((r.get("date", ""), as_, hs, False))
    if not mine:
        return None
    mine.sort(key=lambda x: x[0])
    last = mine[-10:]
    wins = sum(1 for _, f, a, _ in last if f > a)
    draws = sum(1 for _, f, a, _ in last if f == a)
    losses = len(last) - wins - draws
    streak, kind = 0, None
    for _, f, a, _ in reversed(last):
        k = "勝" if f > a else ("和" if f == a else "敗")
        if kind is None:
            kind = k
        if k != kind:
            break
        streak += 1
    home = [x for x in last if x[3]]
    away = [x for x in last if not x[3]]
    return {
        "games": len(last), "wins": wins, "draws": draws, "losses": losses,
        "avg_for": round(sum(x[1] for x in last) / len(last), 2),
        "avg_against": round(sum(x[2] for x in last) / len(last), 2),
        "streak": f"{streak}連{kind}" if streak >= 2 else "",
        "home_record": f"{sum(1 for x in home if x[1]>x[2])}勝{sum(1 for x in home if x[1]==x[2])}和{sum(1 for x in home if x[1]<x[2])}敗" if home else "",
        "away_record": f"{sum(1 for x in away if x[1]>x[2])}勝{sum(1 for x in away if x[1]==x[2])}和{sum(1 for x in away if x[1]<x[2])}敗" if away else "",
        "last_date": last[-1][0],
    }


def fmt_summary(name: str, s: dict, source: str) -> str:
    parts = [f"{name} 近{s['games']}場 {s['wins']}勝{s['draws']}和{s['losses']}敗",
             f"場均得 {s['avg_for']}、失 {s['avg_against']}"]
    if s.get("streak"):
        parts.append(s["streak"])
    if s.get("home_record"):
        parts.append(f"主場 {s['home_record']}")
    if s.get("away_record"):
        parts.append(f"客場 {s['away_record']}")
    return "、".join(parts) + f"（{source}）"


# ---------- ESPN ----------
def espn_team_stats(sport_zh: str, team_en: str, league_key: str = "") -> dict | None:
    sport = SPORT_EN.get(sport_zh)
    if not sport or sport in ("tennis", "volleyball", "darts"):
        return None
    q = urllib.parse.quote(team_en)
    data = http_get_json(f"https://site.web.api.espn.com/apis/search/v2?limit=5&query={q}")
    team_id = league = display = None
    for res in (data or {}).get("results") or []:
        if res.get("type") != "team":
            continue
        for c in res.get("contents") or []:
            if c.get("sport") != sport:
                continue
            if not name_similar(team_en, c.get("displayName", "")):
                continue
            uid = str(c.get("uid") or "")
            mm = re.search(r"t:(\d+)", uid)
            if not mm:
                continue
            team_id, display = mm.group(1), c.get("displayName")
            league = league_key or c.get("defaultLeagueSlug") or ""
            break
        if team_id:
            break
    if not team_id or not league:
        return None
    sched = http_get_json(
        f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/teams/{team_id}/schedule")
    results = []
    for ev in (sched or {}).get("events") or []:
        comp = (ev.get("competitions") or [{}])[0]
        if not ((comp.get("status") or {}).get("type") or {}).get("completed"):
            continue
        sides = {}
        for c in comp.get("competitors") or []:
            sides[c.get("homeAway")] = (c.get("team") or {}).get("displayName", ""), c.get("score")
        if "home" in sides and "away" in sides:
            results.append({"date": str(ev.get("date") or "")[:10],
                            "home": sides["home"][0], "away": sides["away"][0],
                            "home_score": sides["home"][1], "away_score": sides["away"][1]})
    summary = summarize_results(results, display or team_en)
    if not summary:
        return None
    summary.update({"source": "ESPN 公開 API", "team_en": display, "league": league})
    return summary


# ---------- TheSportsDB ----------
def tsdb_team_stats(sport_zh: str, team_en: str) -> dict | None:
    q = urllib.parse.quote(team_en)
    data = http_get_json(f"https://www.thesportsdb.com/api/v1/json/{THESPORTSDB_KEY}/searchteams.php?t={q}")
    want = TSDB_SPORT.get(sport_zh, "")
    team = None
    for t in (data or {}).get("teams") or []:
        if want and t.get("strSport") != want:
            continue
        alt_segments = [s.strip() for s in str(t.get("strTeamAlternate") or "").split(",")]
        if name_similar(team_en, t.get("strTeam", "")) or any(norm_name(team_en) == norm_name(s) for s in alt_segments if s):
            team = t
            break
    if not team:
        return None
    last = http_get_json(
        f"https://www.thesportsdb.com/api/v1/json/{THESPORTSDB_KEY}/eventslast.php?id={team['idTeam']}")
    results = [{"date": e.get("dateEvent", ""), "home": e.get("strHomeTeam", ""),
                "away": e.get("strAwayTeam", ""), "home_score": e.get("intHomeScore"),
                "away_score": e.get("intAwayScore")}
               for e in (last or {}).get("results") or []]
    summary = summarize_results(results, team.get("strTeam", team_en))
    if not summary:
        return None
    summary.update({"source": "TheSportsDB", "team_en": team.get("strTeam"),
                    "league": team.get("strLeague") or ""})
    return summary


# ---------- NHL 官方 ----------
def nhl_team_stats(team_en: str) -> dict | None:
    data = http_get_json("https://api-web.nhle.com/v1/standings/now")
    for row in (data or {}).get("standings") or []:
        name = ((row.get("teamName") or {}).get("default") or "")
        if not name_similar(team_en, name):
            continue
        gp = row.get("gamesPlayed") or 0
        if not gp:
            return None
        return {"games": gp, "wins": row.get("wins"), "draws": row.get("otLosses"),
                "losses": row.get("losses"),
                "avg_for": round((row.get("goalFor") or 0) / gp, 2),
                "avg_against": round((row.get("goalAgainst") or 0) / gp, 2),
                "streak": f"{row.get('streakCount')}連{'勝' if row.get('streakCode')=='W' else '敗'}" if (row.get("streakCount") or 0) >= 2 else "",
                "home_record": "", "away_record": "", "last_date": "",
                "source": "NHL 官方 API", "team_en": name, "league": "NHL",
                "season_record": True, "points": row.get("points")}
    return None


# ---------- MLB Stats ----------
def mlb_team_stats(team_en: str) -> dict | None:
    data = http_get_json("https://statsapi.mlb.com/api/v1/standings?leagueId=103,104")
    for rec in (data or {}).get("records") or []:
        for tr in rec.get("teamRecords") or []:
            name = (tr.get("team") or {}).get("name", "")
            if not name_similar(team_en, name):
                continue
            gp = (tr.get("wins") or 0) + (tr.get("losses") or 0)
            if not gp:
                return None
            return {"games": gp, "wins": tr.get("wins"), "draws": 0, "losses": tr.get("losses"),
                    "avg_for": round((tr.get("runsScored") or 0) / gp, 2),
                    "avg_against": round((tr.get("runsAllowed") or 0) / gp, 2),
                    "streak": (tr.get("streak") or {}).get("streakCode", ""),
                    "home_record": "", "away_record": "", "last_date": "",
                    "source": "MLB Stats API", "team_en": name, "league": "MLB",
                    "season_record": True}
    return None


# ---------- OpenLigaDB（德國足球） ----------
def openliga_team_stats(team_en: str, league_key: str = "") -> dict | None:
    leagues = [league_key] if league_key in ("bl1", "bl2", "bl3") else ["bl1", "bl2"]
    for lg in leagues:
        table = http_get_json(f"https://api.openligadb.de/getbltable/{lg}/2026")
        for row in table or []:
            name = row.get("teamName", "")
            if not name_similar(team_en, name):
                continue
            gp = row.get("matches") or 0
            if not gp:
                return None
            return {"games": gp, "wins": row.get("won"), "draws": row.get("draw"),
                    "losses": row.get("lost"),
                    "avg_for": round((row.get("goals") or 0) / gp, 2),
                    "avg_against": round((row.get("opponentGoals") or 0) / gp, 2),
                    "streak": "", "home_record": "", "away_record": "", "last_date": "",
                    "source": "OpenLigaDB", "team_en": name, "league": lg.upper(),
                    "season_record": True, "points": row.get("points")}
    return None


# ---------- football-data.org（需 token，沒設定跳過） ----------
def football_data_team_stats(team_en: str, league_key: str = "") -> dict | None:
    if not FOOTBALL_DATA_KEY:
        return None
    comps = [league_key] if league_key else ["PL", "PD", "BL1", "SA", "FL1"]
    for comp in comps:
        data = http_get_json(f"https://api.football-data.org/v4/competitions/{comp}/standings",
                             headers={"X-Auth-Token": FOOTBALL_DATA_KEY})
        for st in (data or {}).get("standings") or []:
            if st.get("type") != "TOTAL":
                continue
            for row in st.get("table") or []:
                name = (row.get("team") or {}).get("name", "")
                if not name_similar(team_en, name):
                    continue
                gp = row.get("playedGames") or 0
                if not gp:
                    return None
                return {"games": gp, "wins": row.get("won"), "draws": row.get("draw"),
                        "losses": row.get("lost"),
                        "avg_for": round((row.get("goalsFor") or 0) / gp, 2),
                        "avg_against": round((row.get("goalsAgainst") or 0) / gp, 2),
                        "streak": "", "home_record": "", "away_record": "", "last_date": "",
                        "source": "football-data.org", "team_en": name, "league": comp,
                        "season_record": True, "points": row.get("points")}
    return None


def fetch_team_stats(sport_zh: str, team_en: str, league_key: str = "") -> tuple[dict | None, list[str]]:
    """依球類依序查來源，回傳 (統計或 None, 查過的來源清單)。"""
    checked: list[str] = []
    if not team_en:
        return None, checked
    plan: list[tuple[str, Any]] = []
    if sport_zh == "冰球":
        plan = [("NHL 官方 API", lambda: nhl_team_stats(team_en)),
                ("ESPN 公開 API", lambda: espn_team_stats(sport_zh, team_en, league_key)),
                ("TheSportsDB", lambda: tsdb_team_stats(sport_zh, team_en))]
    elif sport_zh == "棒球":
        plan = [("MLB Stats API", lambda: mlb_team_stats(team_en)),
                ("ESPN 公開 API", lambda: espn_team_stats(sport_zh, team_en, league_key)),
                ("TheSportsDB", lambda: tsdb_team_stats(sport_zh, team_en))]
    elif sport_zh in ("足球", "五人制足球"):
        plan = [("ESPN 公開 API", lambda: espn_team_stats(sport_zh, team_en, league_key)),
                ("OpenLigaDB", lambda: openliga_team_stats(team_en, league_key)),
                ("TheSportsDB", lambda: tsdb_team_stats(sport_zh, team_en))]
        if FOOTBALL_DATA_KEY:
            plan.append(("football-data.org", lambda: football_data_team_stats(team_en, league_key)))
    else:
        plan = [("ESPN 公開 API", lambda: espn_team_stats(sport_zh, team_en, league_key)),
                ("TheSportsDB", lambda: tsdb_team_stats(sport_zh, team_en))]
    for label, fn in plan:
        checked.append(label)
        try:
            stats = fn()
        except Exception:
            stats = None
        if stats:
            return stats, checked
    return None, checked


def fetch_match_data(m: dict) -> dict:
    """逐場查兩隊數據。回傳含 away/home 統計、查過來源、狀態的 dict。"""
    sport = str(m.get("sport") or "")
    league_key = str(m.get("league_key") or "").strip()
    out: dict[str, Any] = {"checked_sources": [], "away": None, "home": None,
                           "away_en": "", "home_en": "", "notes": []}
    for side in ("away", "home"):
        zh = str(m.get(f"{side}_team") or "")
        en, how = english_name(m, side)
        out[f"{side}_en"] = en
        if is_youth(zh):
            out["notes"].append(f"{zh} 為青年隊，公開 API 無青年隊戰績，不以成年隊數據冒充")
            continue
        if not en:
            out["notes"].append(f"{zh} 查不到英文名對照，無法配對 API")
            continue
        stats, checked = fetch_team_stats(sport, en, league_key)
        for c in checked:
            if c not in out["checked_sources"]:
                out["checked_sources"].append(c)
        if stats:
            stats["name_source"] = how
            out[side] = stats
        else:
            out["notes"].append(f"{zh}（{en}）在查過的來源找不到可配對戰績")
    found = [s for s in (out["away"], out["home"]) if s]
    out["status"] = "both" if len(found) == 2 else ("one" if found else "none")
    out["sources_used"] = sorted({s["source"] for s in found})
    return out


# ---------- 對答案：查已結束場次實際比分 ----------
def _result_from_events(events: list[dict], away_en: str, home_en: str) -> dict | None:
    for r in events:
        if name_similar(away_en, r.get("away", "")) and name_similar(home_en, r.get("home", "")):
            try:
                return {"away_score": float(r["away_score"]), "home_score": float(r["home_score"]),
                        "corners_total": r.get("corners_total"), "source": r.get("source", "")}
            except (TypeError, ValueError, KeyError):
                continue
    return None


def find_result(sport_zh: str, away_en: str, home_en: str, date_str: str,
                league_key: str = "") -> dict | None:
    """用免費 API 查實際比分。查不到回 None（不編造）。date_str=YYYY-MM-DD（台北）。"""
    if not away_en or not home_en:
        return None
    sport = SPORT_EN.get(sport_zh)
    # ESPN scoreboard（先用 league_key，否則用搜尋到的聯賽）
    leagues = [league_key] if league_key else []
    if sport and sport not in ("tennis", "volleyball", "darts"):
        for en in (away_en, home_en):
            data = http_get_json(
                f"https://site.web.api.espn.com/apis/search/v2?limit=5&query={urllib.parse.quote(en)}")
            for res in (data or {}).get("results") or []:
                if res.get("type") != "team":
                    continue
                for c in res.get("contents") or []:
                    if c.get("sport") == sport and name_similar(en, c.get("displayName", "")):
                        slug = c.get("defaultLeagueSlug")
                        if slug and slug not in leagues:
                            leagues.append(slug)
        for league in leagues[:3]:
            for d in (date_str,):
                ymd = d.replace("-", "")
                data = http_get_json(
                    f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard?dates={ymd}")
                events = []
                for ev in (data or {}).get("events") or []:
                    comp = (ev.get("competitions") or [{}])[0]
                    if not ((comp.get("status") or {}).get("type") or {}).get("completed"):
                        continue
                    sides = {}
                    for c in comp.get("competitors") or []:
                        sides[c.get("homeAway")] = ((c.get("team") or {}).get("displayName", ""),
                                                    c.get("score"))
                    if "home" in sides and "away" in sides:
                        events.append({"home": sides["home"][0], "away": sides["away"][0],
                                       "home_score": sides["home"][1], "away_score": sides["away"][1],
                                       "corners_total": None, "source": "ESPN 公開 API"})
                found = _result_from_events(events, away_en, home_en)
                if found:
                    return found
    # MLB Stats schedule
    if sport_zh == "棒球":
        data = http_get_json(f"https://statsapi.mlb.com/api/v1/schedule?sportId=1&date={date_str}")
        events = []
        for day in (data or {}).get("dates") or []:
            for g in day.get("games") or []:
                if ((g.get("status") or {}).get("abstractGameState")) != "Final":
                    continue
                events.append({"home": ((g.get("teams") or {}).get("home") or {}).get("team", {}).get("name", ""),
                               "away": ((g.get("teams") or {}).get("away") or {}).get("team", {}).get("name", ""),
                               "home_score": ((g.get("teams") or {}).get("home") or {}).get("score"),
                               "away_score": ((g.get("teams") or {}).get("away") or {}).get("score"),
                               "corners_total": None, "source": "MLB Stats API"})
        found = _result_from_events(events, away_en, home_en)
        if found:
            return found
    # OpenLigaDB（德國足球）
    if sport_zh in ("足球", "五人制足球"):
        for lg in ([league_key] if league_key in ("bl1", "bl2", "bl3") else ["bl1", "bl2"]):
            data = http_get_json(f"https://api.openligadb.de/getmatchdata/{lg}/2026")
            events = []
            for g in data or []:
                if not g.get("matchIsFinished"):
                    continue
                res = [r for r in g.get("matchResults") or [] if r.get("resultTypeID") == 2]
                if not res:
                    continue
                events.append({"home": (g.get("team1") or {}).get("teamName", ""),
                               "away": (g.get("team2") or {}).get("teamName", ""),
                               "home_score": res[0].get("pointsTeam1"),
                               "away_score": res[0].get("pointsTeam2"),
                               "corners_total": None, "source": "OpenLigaDB"})
            found = _result_from_events(events, away_en, home_en)
            if found:
                return found
    # TheSportsDB 近期賽果
    for en in (away_en, home_en):
        q = urllib.parse.quote(en)
        data = http_get_json(f"https://www.thesportsdb.com/api/v1/json/{THESPORTSDB_KEY}/searchteams.php?t={q}")
        want = TSDB_SPORT.get(sport_zh, "")
        for t in (data or {}).get("teams") or []:
            if want and t.get("strSport") != want:
                continue
            alt = [s.strip() for s in str(t.get("strTeamAlternate") or "").split(",")]
            if not (name_similar(en, t.get("strTeam", "")) or
                    any(norm_name(en) == norm_name(s) for s in alt if s)):
                continue
            last = http_get_json(
                f"https://www.thesportsdb.com/api/v1/json/{THESPORTSDB_KEY}/eventslast.php?id={t['idTeam']}")
            events = [{"home": e.get("strHomeTeam", ""), "away": e.get("strAwayTeam", ""),
                       "home_score": e.get("intHomeScore"), "away_score": e.get("intAwayScore"),
                       "corners_total": None, "source": "TheSportsDB"}
                      for e in (last or {}).get("results") or []]
            found = _result_from_events(events, away_en, home_en)
            if found:
                return found
            break
    return None
