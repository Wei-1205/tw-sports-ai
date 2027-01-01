"""台灣運彩清單核對版分析引擎。

原則：
- 只分析 data/tw_slate.json 裡「核對過的台灣運彩清單」。
  清單由 Muse 凌晨/中午排程用使用者 Chrome 讀
  sportslottery.com.tw 當日賽事頁、逐場核對後匯出。
- The Odds API 是國際莊家賠率，不是台灣運彩資料，
  永遠不當作台灣運彩場次/賠率使用（預設連抓都不抓）。
- 沒有核對清單、清單過期或核對不過時，輸出 0 場並標明原因，
  不產生示範資料、不猜場次。
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
DATA_DIR = Path("data")
WEIGHTS_PATH = DATA_DIR / "weights.json"
SLATE_PATH = DATA_DIR / "tw_slate.json"
LATEST_PATH = DATA_DIR / "latest.json"
HISTORY_DIR = DATA_DIR / "history"
TARGET_ACCURACY = 0.65
TW_HOST = "sportslottery.com.tw"
CJK = re.compile(r"[一-鿿]")


def load_json(path: Path, default: Any) -> Any:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TAIPEI)
    return dt.astimezone(TAIPEI)


def valid_odds(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 1.0


def remove_vig(odds_list: list[float]) -> list[float]:
    inv = [1.0 / o for o in odds_list if o and o > 1.0]
    total = sum(inv)
    if total <= 0:
        return [0.0 for _ in odds_list]
    return [(1.0 / o) / total if (o and o > 1.0) else 0.0 for o in odds_list]


def poisson_pmf(lam: float, k: int) -> float:
    return (math.exp(-lam) * (lam ** k)) / math.factorial(k)


def validate_slate(slate: Any, today: str) -> dict[str, Any]:
    """回傳 {status, matches(通過核對), rejected[{event_id, reason}], meta}。

    status: verified / empty / stale / rejected
    整批拒絕：來源不是台灣運彩、日期篩選不對、場數/球類對不上。
    逐場拒絕：缺場次編號、隊名無中文、開賽日期不對、編號重複、賠率異常。
    """
    meta = {
        "source": "台灣運彩 sportslottery.com.tw",
        "source_url": None,
        "verified_date": None,
        "date_filter_label": None,
        "batch_id": None,
        "window": None,
        "fetched_at": None,
    }
    if not isinstance(slate, dict):
        return {"status": "rejected", "matches": [], "rejected": [{"event_id": None, "reason": "tw_slate.json 格式不是物件"}], "meta": meta}

    for key in meta:
        if key in slate:
            meta[key] = slate[key]
    meta["source"] = "台灣運彩 sportslottery.com.tw"
    matches = slate.get("matches")

    if not isinstance(matches, list) or len(matches) == 0:
        return {"status": "empty", "matches": [], "rejected": [], "meta": meta,
                "note": "尚無核對過的台灣運彩清單，等待凌晨/中午排程讀取匯出。"}

    # --- 整批核對 ---
    batch_errors = []
    if slate.get("source") != "taiwan_sportslottery":
        batch_errors.append("source 不是 taiwan_sportslottery")
    host = urlparse(str(slate.get("source_url") or "")).hostname or ""
    if host != TW_HOST and not host.endswith("." + TW_HOST):
        batch_errors.append(f"source_url 不是 {TW_HOST}")
    if slate.get("date_filter_label") not in ("今天", "今日"):
        batch_errors.append("date_filter_label 不是「今天」")
    verified_date = slate.get("verified_date")
    fetched = parse_dt(slate.get("fetched_at"))
    if not verified_date or fetched is None:
        batch_errors.append("缺 verified_date 或 fetched_at")
    elif fetched.strftime("%Y-%m-%d") != verified_date:
        batch_errors.append("fetched_at 日期與 verified_date 不一致")
    if not slate.get("batch_id"):
        batch_errors.append("缺 batch_id")
    expected = slate.get("expected_count")
    if expected is not None and expected != len(matches):
        batch_errors.append(f"expected_count={expected} 與實際 {len(matches)} 場不一致")
    sports_present = slate.get("sports_present")
    if isinstance(sports_present, list) and sports_present:
        actual_sports = sorted({str(m.get("sport")) for m in matches if isinstance(m, dict)})
        if sorted(map(str, sports_present)) != actual_sports:
            batch_errors.append(f"sports_present {sports_present} 與清單球類 {actual_sports} 不一致")

    if batch_errors:
        return {"status": "rejected", "matches": [],
                "rejected": [{"event_id": None, "reason": "整批拒絕：" + "；".join(batch_errors)}],
                "meta": meta}
    if verified_date != today:
        return {"status": "stale", "matches": [], "rejected": [], "meta": meta,
                "note": f"清單是 {verified_date} 的，今天是 {today}，不分析舊清單。"}

    # --- 逐場核對 ---
    ok, rejected, seen = [], [], set()
    for m in matches:
        if not isinstance(m, dict):
            rejected.append({"event_id": None, "reason": "場次格式錯誤"})
            continue
        eid = str(m.get("event_id") or "").strip()
        reasons = []
        if not eid:
            reasons.append("缺場次編號")
        elif eid in seen:
            reasons.append("場次編號重複")
        home, away = str(m.get("home_team") or ""), str(m.get("away_team") or "")
        if not CJK.search(home) or not CJK.search(away):
            reasons.append("隊名不是台灣運彩中文名")
        if home and home == away:
            reasons.append("主客隊相同")
        if not str(m.get("sport") or "").strip():
            reasons.append("缺球類")
        start = parse_dt(m.get("commence_time"))
        if start is None:
            reasons.append("缺開賽時間")
        elif start.strftime("%Y-%m-%d") != verified_date:
            reasons.append("開賽日期與核對日期不一致")
        odds = m.get("odds") or {}
        for side in ("home", "draw", "away"):
            if odds.get(side) is not None and not valid_odds(odds.get(side)):
                reasons.append(f"{side} 賠率異常")
        if reasons:
            rejected.append({"event_id": eid or None, "reason": "；".join(reasons)})
        else:
            seen.add(eid)
            ok.append(m)
    return {"status": "verified" if ok else "rejected", "matches": ok,
            "rejected": rejected, "meta": meta}


def estimate_football_extras(home_prob: float, away_prob: float) -> dict[str, Any]:
    lam_home = round(max(0.6, min(2.6, 1.35 + (home_prob - away_prob) * 1.4)), 2)
    lam_away = round(max(0.5, min(2.4, 1.15 + (away_prob - home_prob) * 1.2)), 2)
    best_score, best_p = "1-1", 0.0
    for h in range(5):
        for a in range(5):
            p = poisson_pmf(lam_home, h) * poisson_pmf(lam_away, a)
            if p > best_p:
                best_p, best_score = p, f"{h}-{a}"
    est_corners = round(8.5 + (lam_home + lam_away) * 0.65, 1)
    return {
        "correct_score": {"pick": best_score, "prob": round(best_p, 4),
                          "note": f"模型估算（非運彩盤口）xG 主 {lam_home} / 客 {lam_away}"},
        "corners": {"line": 9.5, "pick": "大 9.5 角球" if est_corners >= 9.9 else "小 9.5 角球",
                    "est_total": est_corners, "prob": 0.56 if abs(est_corners - 9.5) >= 0.4 else 0.50,
                    "note": "模型基準 9.5，非運彩官方角球盤口"},
    }


def analyze_match(m: dict[str, Any], meta: dict[str, Any], weights: dict[str, Any]) -> dict[str, Any]:
    home, away = m["home_team"], m["away_team"]
    odds = m.get("odds") or {}
    candidates = []
    if valid_odds(odds.get("home")):
        candidates.append((f"{home} 主勝", float(odds["home"])))
    if valid_odds(odds.get("draw")):
        candidates.append(("和局", float(odds["draw"])))
    if valid_odds(odds.get("away")):
        candidates.append((f"{away} 客勝", float(odds["away"])))
    if candidates:
        probs = remove_vig([c[1] for c in candidates])
        idx = max(range(len(candidates)), key=lambda i: probs[i])
        moneyline = {"pick": candidates[idx][0], "odds": candidates[idx][1],
                     "prob": round(probs[idx], 4), "note": "台灣運彩賠率去水估計"}
        prob_by_label = {candidates[i][0]: probs[i] for i in range(len(candidates))}
        home_prob = prob_by_label.get(f"{home} 主勝", 0.0)
        away_prob = prob_by_label.get(f"{away} 客勝", 0.0)
    else:
        moneyline = {"pick": "賠率未開/鎖盤", "odds": 0.0, "prob": 0.0,
                     "note": "台灣運彩頁面未顯示獨贏賠率，不猜"}
        home_prob = away_prob = 0.0

    spread = m.get("spread") or {}
    if spread.get("line") is not None and valid_odds(spread.get("home_odds")) and valid_odds(spread.get("away_odds")):
        p = remove_vig([float(spread["home_odds"]), float(spread["away_odds"])])
        if p[0] >= p[1]:
            spread_pick = {"pick": f"{home} {float(spread['line']):+g}", "odds": float(spread["home_odds"]), "prob": round(p[0], 4)}
        else:
            spread_pick = {"pick": f"{away} {-float(spread['line']):+g}", "odds": float(spread["away_odds"]), "prob": round(p[1], 4)}
    else:
        spread_pick = {"pick": "盤口線查不到", "odds": 0.0, "prob": 0.0,
                       "note": "清單未帶來源讓分線，不編造"}

    total = m.get("total") or {}
    if total.get("line") is not None and valid_odds(total.get("over_odds")) and valid_odds(total.get("under_odds")):
        p = remove_vig([float(total["over_odds"]), float(total["under_odds"])])
        if p[0] >= p[1]:
            total_pick = {"pick": f"大分 {total['line']}", "odds": float(total["over_odds"]), "prob": round(p[0], 4)}
        else:
            total_pick = {"pick": f"小分 {total['line']}", "odds": float(total["under_odds"]), "prob": round(p[1], 4)}
    else:
        total_pick = {"pick": "盤口線查不到", "odds": 0.0, "prob": 0.0,
                      "note": "清單未帶來源大小分線，不編造"}

    if m.get("sport") in ("足球", "五人制足球") and candidates:
        extras = estimate_football_extras(home_prob, away_prob)
    else:
        extras = {"correct_score": {"pick": "不適用", "prob": 0.0, "note": "僅足球提供模型比分"},
                  "corners": {"line": None, "pick": "不適用", "est_total": None, "prob": 0.0}}

    ml_edge = weights.get("markets", {}).get("moneyline", {}).get("min_edge", 0.03)
    threshold = max(0.58, 0.55 + ml_edge * 2)
    tier = "高信心" if moneyline["prob"] >= threshold else ("觀望" if moneyline["prob"] >= 0.52 else "跳過")

    return {
        "event_id": str(m["event_id"]),
        "sport": m.get("sport"),
        "league": m.get("league") or "",
        "country": m.get("country") or "",
        "commence_time": parse_dt(m["commence_time"]).isoformat(),
        "home_team": home,
        "away_team": away,
        "confidence_tier": tier,
        "source": {
            "verified_taiwan_sportslottery": True,
            "source_url": meta.get("source_url"),
            "batch_id": meta.get("batch_id"),
            "fetched_at": meta.get("fetched_at"),
            "odds_snapshot": odds,
        },
        "markets": {"moneyline": moneyline, "spread": spread_pick, "total": total_pick,
                    "corners": extras["corners"], "correct_score": extras["correct_score"]},
        "settled": False,
        "result": None,
    }


def run() -> None:
    now = datetime.now(TAIPEI)
    today = now.strftime("%Y-%m-%d")
    weights = load_json(WEIGHTS_PATH, {
        "target_accuracy": TARGET_ACCURACY, "last_updated": None,
        "overall": {"total_settled": 0, "hits": 0, "accuracy": 0.0, "roi_flat": 0.0},
        "markets": {k: {"weight": 1.0, "min_edge": 0.03, "total": 0, "hits": 0}
                    for k in ("moneyline", "spread", "total", "corners", "correct_score")},
        "sports": {},
    })
    weights["last_updated"] = now.isoformat()
    save_json(WEIGHTS_PATH, weights)

    slate = load_json(SLATE_PATH, {"matches": []})
    result = validate_slate(slate, today)
    games = [analyze_match(m, result["meta"], weights) for m in result["matches"]]

    verification = {
        "status": result["status"],
        "note": result.get("note", ""),
        "checked_at": now.isoformat(),
        "verified_count": len(games),
        "rejected_count": len(result["rejected"]),
        "rejected": result["rejected"],
        "sports_counts": dict(Counter(g["sport"] for g in games)),
        **result["meta"],
    }
    payload = {
        "generated_at": now.isoformat(),
        "verification": verification,
        "cross_check": {
            "source": "The Odds API（國際莊家賠率，非台灣運彩）",
            "enabled": os.getenv("ENABLE_ODDS_CROSSCHECK", "").lower() == "true",
            "used_for_picks": False,
            "note": "國際賠率不作為台灣運彩場次或賠率；本版預設不抓取。",
        },
        "stats": weights["overall"],
        "market_weights": weights["markets"],
        "games": games,
    }
    save_json(LATEST_PATH, payload)
    if games and result["meta"].get("batch_id"):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(result["meta"]["batch_id"]))
        save_json(HISTORY_DIR / f"{safe}.json", payload)
    print(f"verification={result['status']} verified={len(games)} rejected={len(result['rejected'])}")


if __name__ == "__main__":
    run()
