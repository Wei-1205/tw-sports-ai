from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

API_KEY = os.getenv("ODDS_API_KEY", "").strip()
DATA_DIR = Path("data")
WEIGHTS_PATH = DATA_DIR / "weights.json"
LATEST_PATH = DATA_DIR / "latest.json"
HISTORY_DIR = DATA_DIR / "history"

TARGET_ACCURACY = 0.65

# The Odds API 常見主力球種代碼（可依需求增減，免費額度建議精選活躍聯賽）
ACTIVE_SPORT_KEYS = [
    "basketball_nba",
    "basketball_euroleague",
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_italy_serie_a",
    "soccer_germany_bundesliga",
    "baseball_mlb",
    "icehockey_nhl",
    "americanfootball_nfl",
    "tennis_atp_australian_open",
]

SPORT_ZH_MAP = {
    "basketball": "籃球",
    "soccer": "足球",
    "baseball": "棒球",
    "icehockey": "冰球",
    "americanfootball": "美式足球",
    "tennis": "網球",
}


def load_json(path: Path, default: Any) -> Any:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def remove_vig(odds_list: list[float]) -> list[float]:
    """用比例法去除莊家抽水，取得較貼近真實的基準勝率。"""
    inv = [1.0 / o for o in odds_list if o and o > 1.0]
    total = sum(inv)
    if total <= 0:
        return [0.0 for _ in odds_list]
    return [(1.0 / o) / total if (o and o > 1.0) else 0.0 for o in odds_list]


def poisson_pmf(lam: float, k: int) -> float:
    return (math.exp(-lam) * (lam ** k)) / math.factorial(k)


def estimate_soccer_score_and_corners(home_prob: float, away_prob: float) -> dict[str, Any]:
    """
    以去水後勝負機率反推期望進球數 (xG)，再用 Poisson 分佈推估最可能比分與角球大小基準。
    """
    lam_home = round(max(0.6, min(2.6, 1.35 + (home_prob - away_prob) * 1.4)), 2)
    lam_away = round(max(0.5, min(2.4, 1.15 + (away_prob - home_prob) * 1.2)), 2)

    best_score = "1-1"
    best_p = 0.0
    for h in range(5):
        for a in range(5):
            p = poisson_pmf(lam_home, h) * poisson_pmf(lam_away, a)
            if p > best_p:
                best_p = p
                best_score = f"{h}-{a}"

    est_corners = round(8.5 + (lam_home + lam_away) * 0.65, 1)
    corners_line = 9.5
    corners_pick = "大 9.5 角球" if est_corners >= corners_line + 0.4 else "小 9.5 角球"

    return {
        "correct_score": {
            "pick": best_score,
            "prob": round(best_p, 4),
            "note": f"xG 估算 主 {lam_home} / 客 {lam_away}",
        },
        "corners": {
            "line": corners_line,
            "pick": corners_pick,
            "est_total": est_corners,
            "prob": 0.56 if abs(est_corners - corners_line) >= 0.4 else 0.50,
        },
    }


def fetch_odds_for_sport(sport_key: str) -> list[dict[str, Any]]:
    if not API_KEY:
        return []
    url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds/"
    params = {
        "apiKey": API_KEY,
        "regions": "eu,us",
        "markets": "h2h,spreads,totals",
        "oddsFormat": "decimal",
    }
    try:
        resp = requests.get(url, params=params, timeout=20)
        if resp.status_code == 200:
            return resp.json()
    except requests.RequestException:
        pass
    return []


def fetch_scores_for_sport(sport_key: str) -> list[dict[str, Any]]:
    if not API_KEY:
        return []
    url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/scores/"
    params = {
        "apiKey": API_KEY,
        "daysFrom": 2,
    }
    try:
        resp = requests.get(url, params=params, timeout=20)
        if resp.status_code == 200:
            return resp.json()
    except requests.RequestException:
        pass
    return []


def extract_best_markets(event: dict[str, Any], weights: dict[str, Any]) -> dict[str, Any]:
    """從各家莊家整理出：獨贏(h2h)、受讓(spreads)、大小分(totals) 並套用動態門檻。"""
    home = event.get("home_team", "")
    away = event.get("away_team", "")
    bookmakers = event.get("bookmakers", [])
    sport_prefix = event.get("sport_key", "").split("_")[0]

    h2h_odds: dict[str, list[float]] = {home: [], away: [], "Draw": []}
    spread_pick = None
    total_pick = None

    for bm in bookmakers:
        for mk in bm.get("markets", []):
            key = mk.get("key")
            outcomes = mk.get("outcomes", [])
            if key == "h2h":
                for o in outcomes:
                    name = o.get("name")
                    price = o.get("price")
                    if name in h2h_odds and isinstance(price, (int, float)):
                        h2h_odds[name].append(float(price))
            elif key == "spreads" and spread_pick is None and len(outcomes) >= 2:
                o0, o1 = outcomes[0], outcomes[1]
                probs = remove_vig([float(o0.get("price", 1.9)), float(o1.get("price", 1.9))])
                idx = 0 if probs[0] >= probs[1] else 1
                chosen = outcomes[idx]
                pt = chosen.get("point")
                spread_pick = {
                    "pick": f"{chosen.get('name')} {pt:+g}" if pt is not None else chosen.get("name"),
                    "odds": float(chosen.get("price", 0)),
                    "prob": round(probs[idx], 4),
                }
            elif key == "totals" and total_pick is None and len(outcomes) >= 2:
                o0, o1 = outcomes[0], outcomes[1]
                probs = remove_vig([float(o0.get("price", 1.9)), float(o1.get("price", 1.9))])
                idx = 0 if probs[0] >= probs[1] else 1
                chosen = outcomes[idx]
                label = "大分" if chosen.get("name") == "Over" else "小分"
                total_pick = {
                    "pick": f"{label} {chosen.get('point')}",
                    "odds": float(chosen.get("price", 0)),
                    "prob": round(probs[idx], 4),
                }

    avg_home = sum(h2h_odds[home]) / len(h2h_odds[home]) if h2h_odds[home] else 0.0
    avg_away = sum(h2h_odds[away]) / len(h2h_odds[away]) if h2h_odds[away] else 0.0
    avg_draw = sum(h2h_odds["Draw"]) / len(h2h_odds["Draw"]) if h2h_odds["Draw"] else 0.0

    probs_raw = [avg_home, avg_away] + ([avg_draw] if avg_draw > 1.0 else [])
    fair = remove_vig(probs_raw)
    fair_home = fair[0] if len(fair) > 0 else 0.0
    fair_away = fair[1] if len(fair) > 1 else 0.0
    fair_draw = fair[2] if len(fair) > 2 else 0.0

    ml_candidates = [
        (f"{home} 主勝", fair_home, avg_home),
        (f"{away} 客勝", fair_away, avg_away),
    ]
    if fair_draw > 0:
        ml_candidates.append(("和局", fair_draw, avg_draw))
    best_ml = max(ml_candidates, key=lambda x: x[1])

    # 足球自動補充角球與正確比分模型
    extra = estimate_soccer_score_and_corners(fair_home, fair_away) if sport_prefix == "soccer" else {
        "correct_score": {"pick": "不適用", "prob": 0.0, "note": "僅足球提供泊松比分"},
        "corners": {"line": None, "pick": "不適用", "est_total": None, "prob": 0.0},
    }

    # 依據目前動態權重與門檻決定是否列為「高信心」
    ml_min_edge = weights["markets"]["moneyline"]["min_edge"]
    min_prob_for_65 = max(0.58, 0.55 + ml_min_edge * 2)
    confidence = "高信心" if best_ml[1] >= min_prob_for_65 else ("觀望" if best_ml[1] >= 0.52 else "跳過")

    return {
        "event_id": event.get("id"),
        "sport": SPORT_ZH_MAP.get(sport_prefix, sport_prefix),
        "league": event.get("sport_title", ""),
        "commence_time": event.get("commence_time", ""),
        "home_team": home,
        "away_team": away,
        "confidence_tier": confidence,
        "markets": {
            "moneyline": {
                "pick": best_ml[0],
                "odds": round(best_ml[2], 2),
                "prob": round(best_ml[1], 4),
            },
            "spread": spread_pick or {"pick": "無盤口", "odds": 0.0, "prob": 0.0},
            "total": total_pick or {"pick": "無盤口", "odds": 0.0, "prob": 0.0},
            "corners": extra["corners"],
            "correct_score": extra["correct_score"],
        },
        "settled": False,
        "result": None,
    }


def settle_and_recalibrate(weights: dict[str, Any]) -> None:
    """讀取歷史賽果對帳，並依目標 65% 自動微調各盤口權重與門檻。"""
    if not HISTORY_DIR.exists():
        return

    score_map: dict[str, tuple[int, int]] = {}
    for sk in ACTIVE_SPORT_KEYS:
        for g in fetch_scores_for_sport(sk):
            if g.get("completed") and g.get("scores"):
                home = g.get("home_team")
                away = g.get("away_team")
                hs = as_ = None
                for s in g["scores"]:
                    if s.get("name") == home:
                        hs = int(s.get("score", 0))
                    elif s.get("name") == away:
                        as_ = int(s.get("score", 0))
                if hs is not None and as_ is not None:
                    score_map[g["id"]] = (hs, as_)

    for hist_file in sorted(HISTORY_DIR.glob("*.json")):
        batch = load_json(hist_file, {})
        changed = False
        for game in batch.get("games", []):
            if game.get("settled") or game.get("event_id") not in score_map:
                continue
            hs, as_ = score_map[game["event_id"]]
            ml_pick = game["markets"]["moneyline"]["pick"]
            hit = (
                (hs > as_ and "主勝" in ml_pick)
                or (as_ > hs and "客勝" in ml_pick)
                or (hs == as_ and "和局" in ml_pick)
            )
            game["settled"] = True
            game["result"] = "HIT" if hit else "MISS"
            changed = True

            # 更新總體與盤口帳本
            weights["overall"]["total_settled"] += 1
            if hit:
                weights["overall"]["hits"] += 1
            mk = weights["markets"]["moneyline"]
            mk["total"] += 1
            if hit:
                mk["hits"] += 1

            # 更新各球種帳本
            sp = game["sport"]
            sp_stat = weights["sports"].setdefault(sp, {"total": 0, "hits": 0, "accuracy": 0.0})
            sp_stat["total"] += 1
            if hit:
                sp_stat["hits"] += 1
            sp_stat["accuracy"] = round(sp_stat["hits"] / sp_stat["total"], 4)

        if changed:
            save_json(hist_file, batch)

    total = weights["overall"]["total_settled"]
    if total > 0:
        weights["overall"]["accuracy"] = round(weights["overall"]["hits"] / total, 4)

    # 動態微調規則：目標 65%
    for mk_name, mk_data in weights["markets"].items():
        if mk_data["total"] >= 10:
            acc = mk_data["hits"] / mk_data["total"]
            if acc < TARGET_ACCURACY:
                mk_data["weight"] = round(max(0.2, mk_data["weight"] - 0.05), 2)
                mk_data["min_edge"] = round(min(0.12, mk_data["min_edge"] + 0.01), 3)
            else:
                mk_data["weight"] = round(min(1.5, mk_data["weight"] + 0.03), 2)
                mk_data["min_edge"] = round(max(0.02, mk_data["min_edge"] - 0.005), 3)

    weights["last_updated"] = datetime.now(timezone.utc).isoformat()


def run() -> None:
    weights = load_json(WEIGHTS_PATH, {
        "target_accuracy": TARGET_ACCURACY,
        "last_updated": None,
        "overall": {"total_settled": 0, "hits": 0, "accuracy": 0.0, "roi_flat": 0.0},
        "markets": {
            "moneyline": {"weight": 1.0, "min_edge": 0.03, "total": 0, "hits": 0},
            "spread": {"weight": 1.0, "min_edge": 0.03, "total": 0, "hits": 0},
            "total": {"weight": 1.0, "min_edge": 0.03, "total": 0, "hits": 0},
            "corners": {"weight": 0.7, "min_edge": 0.05, "total": 0, "hits": 0},
            "correct_score": {"weight": 0.6, "min_edge": 0.06, "total": 0, "hits": 0},
        },
        "sports": {},
    })

    # 1. 先對帳前幾天賽事並動態調整權重
    settle_and_recalibrate(weights)
    save_json(WEIGHTS_PATH, weights)

    # 2. 抓取今日最新賽事並分析 5 大盤口
    games: list[dict[str, Any]] = []
    if API_KEY:
        for sk in ACTIVE_SPORT_KEYS:
            for ev in fetch_odds_for_sport(sk)[:5]:  # 每聯賽取前 5 場避免免費額度爆表
                games.append(extract_best_markets(ev, weights))
    else:
        # 尚未填入 ODDS_API_KEY 時的測試示範資料
        games = [
            {
                "event_id": "DEMO-SOCCER-01",
                "sport": "足球",
                "league": "EPL",
                "commence_time": datetime.now(timezone.utc).isoformat(),
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "confidence_tier": "高信心",
                "markets": {
                    "moneyline": {"pick": "Arsenal 主勝", "odds": 1.68, "prob": 0.61},
                    "spread": {"pick": "Arsenal -0.75", "odds": 1.92, "prob": 0.56},
                    "total": {"pick": "大分 2.5", "odds": 1.85, "prob": 0.57},
                    "corners": {"line": 9.5, "pick": "大 9.5 角球", "est_total": 10.2, "prob": 0.56},
                    "correct_score": {"pick": "2-1", "prob": 0.11, "note": "xG 估算 主 1.85 / 客 0.95"},
                },
                "settled": False,
                "result": None,
            }
        ]

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stats": weights["overall"],
        "market_weights": weights["markets"],
        "games": games,
    }
    save_json(LATEST_PATH, payload)
    today_tag = datetime.now().strftime("%Y-%m-%d")
    save_json(HISTORY_DIR / f"{today_tag}.json", payload)


if __name__ == "__main__":
    run()
