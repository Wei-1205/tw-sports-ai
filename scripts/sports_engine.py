"""台灣運彩清單核對版（空間同步版）。

原則：
- 只呈現 data/tw_slate.json 裡核對過的台灣運彩清單，預測內容以
  「運彩分析」空間匯出的 prediction 欄位為準，本程式不再自己另算方向。
- 清單沒有 prediction 時誠實標示「無空間預測」，不編造。
- 沒有核對清單、清單過期或核對不過時，輸出 0 場並標明原因，不產生示範資料。
- The Odds API 是國際賠率，不是台灣運彩資料，永遠不當作運彩場次/賠率。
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
SLATE_PATH = DATA_DIR / "tw_slate.json"
LATEST_PATH = DATA_DIR / "latest.json"
HISTORY_DIR = DATA_DIR / "history"
TW_HOST = "sportslottery.com.tw"
CJK = re.compile(r"[一-鿿]")


def load_json(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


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


def valid_odds(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 1.0


def validate_slate(slate: Any, today: str) -> dict[str, Any]:
    meta = {k: (slate.get(k) if isinstance(slate, dict) else None) for k in
            ("source_url", "verified_date", "date_filter_label", "batch_id",
             "batch_label", "window", "fetched_at", "exported_at", "scope_note")}
    meta["source"] = "台灣運彩 sportslottery.com.tw"
    if not isinstance(slate, dict):
        return {"status": "rejected", "matches": [], "meta": meta,
                "rejected": [{"event_id": None, "reason": "tw_slate.json 格式不是物件"}]}
    matches = slate.get("matches")
    if not isinstance(matches, list) or not matches:
        return {"status": "empty", "matches": [], "rejected": [], "meta": meta,
                "note": "尚無核對過的台灣運彩清單，等待凌晨/中午排程讀取匯出。"}

    errors = []
    if slate.get("source") != "taiwan_sportslottery":
        errors.append("source 不是 taiwan_sportslottery")
    host = urlparse(str(slate.get("source_url") or "")).hostname or ""
    if host != TW_HOST and not host.endswith("." + TW_HOST):
        errors.append(f"source_url 不是 {TW_HOST}")
    if slate.get("date_filter_label") not in ("今天", "今日"):
        errors.append("date_filter_label 不是「今天」")
    verified_date, fetched = slate.get("verified_date"), parse_dt(slate.get("fetched_at"))
    if not verified_date or fetched is None:
        errors.append("缺 verified_date 或 fetched_at")
    elif fetched.strftime("%Y-%m-%d") != verified_date:
        errors.append("fetched_at 日期與 verified_date 不一致")
    if not slate.get("batch_id"):
        errors.append("缺 batch_id")
    if slate.get("expected_count") is not None and slate["expected_count"] != len(matches):
        errors.append(f"expected_count={slate['expected_count']} 與實際 {len(matches)} 場不一致")
    sp = slate.get("sports_present")
    if isinstance(sp, list) and sp:
        actual = sorted({str(m.get("sport")) for m in matches if isinstance(m, dict)})
        if sorted(map(str, sp)) != actual:
            errors.append(f"sports_present {sp} 與清單球類 {actual} 不一致")
    if errors:
        return {"status": "rejected", "matches": [], "meta": meta,
                "rejected": [{"event_id": None, "reason": "整批拒絕：" + "；".join(errors)}]}
    if verified_date != today:
        return {"status": "stale", "matches": [], "rejected": [], "meta": meta,
                "note": f"清單是 {verified_date} 的，今天是 {today}，不呈現舊清單。"}

    ok, rejected, seen = [], [], set()
    for m in matches:
        if not isinstance(m, dict):
            rejected.append({"event_id": None, "reason": "場次格式錯誤"}); continue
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
        elif start.strftime("%Y-%m-%d") > verified_date:
            reasons.append("開賽日期晚於核對日期")
        elif start.strftime("%Y-%m-%d") < verified_date and "待對答案" not in str(m.get("status") or ""):
            reasons.append("非今天場次且未標示待對答案")
        for side in ("home", "draw", "away"):
            v = (m.get("odds") or {}).get(side)
            if v is not None and not valid_odds(v):
                reasons.append(f"{side} 賠率異常")
        if reasons:
            rejected.append({"event_id": eid or None, "reason": "；".join(reasons)})
        else:
            seen.add(eid); ok.append(m)
    return {"status": "verified" if ok else "rejected", "matches": ok,
            "rejected": rejected, "meta": meta}


SPORT_BASELINE = {"足球": (1.35, 1.15), "五人制足球": (2.6, 2.3), "籃球": (82.0, 86.0),
                  "冰球": (2.9, 3.1), "網球": (0.9, 1.1), "排球": (1.1, 1.4),
                  "飛鏢": (1.8, 2.3), "棒球": (4.2, 4.5), "美式足球": (21.0, 23.0)}


def remove_vig(odds_list):
    inv = [1.0 / o for o in odds_list if valid_odds(o)]
    total = sum(inv)
    return [(1.0 / o) / total if valid_odds(o) else 0.0 for o in odds_list] if total else [0.0]*len(odds_list)


def github_analyze(m):
    """GitHub 獨立分析：只用清單運彩賠率去水機率＋球類基準預期得分。
    不查戰績時理由明說資料基礎，不假裝有數據。"""
    home, away, sport = m["home_team"], m["away_team"], m.get("sport")
    odds = m.get("odds") or {}
    sides = [("away", f"{away}客勝", odds.get("away")), ("draw", "和局", odds.get("draw")),
             ("home", f"{home}主勝", odds.get("home"))]
    avail = [(k, label, o) for k, label, o in sides if valid_odds(o)]
    if not avail:
        return {"available": False, "note": "清單未顯示獨贏賠率（未開/鎖盤），GitHub 無法獨立分析，不編造。"}
    probs = remove_vig([o for _, _, o in avail])
    prob = {avail[i][0]: probs[i] for i in range(len(avail))}
    best = max(range(len(avail)), key=lambda i: probs[i])
    side, pick, pick_odds = avail[best][0], avail[best][1], avail[best][2]
    base_away, base_home = SPORT_BASELINE.get(sport, (1.2, 1.3))
    edge = prob.get("home", 0) - prob.get("away", 0)
    scale = max(base_home, base_away)
    exp_away = max(0.0, base_away - edge * scale * 1.2)
    exp_home = max(0.0, base_home + edge * scale * 1.2)
    if sport in ("足球", "五人制足球", "冰球", "棒球"):
        score = f"{round(exp_away)}:{round(exp_home)}"
    elif sport in ("網球", "排球", "飛鏢"):
        score = "2:0" if exp_away > exp_home + 0.35 else ("0:2" if exp_home > exp_away + 0.35 else "2:1" if exp_away >= exp_home else "1:2")
    else:
        score = f"{round(exp_away)}:{round(exp_home)}"
    total_exp = exp_away + exp_home
    threshold = {"足球": 2.8, "籃球": 168, "冰球": 5.9, "網球": 2.5, "飛鏢": 4.0}.get(sport)
    total_pick = None
    if threshold is not None:
        total_pick = {"pick": "大分" if total_exp >= threshold else "小分", "threshold": threshold,
                      "expected_total": round(total_exp, 1),
                      "prob": round(min(0.88, 0.5 + abs(total_exp - threshold) / max(threshold, 1) * 0.5), 4),
                      "note": "門檻為模型基準，非運彩官方盤口線"}
    spread_pick = {"pick": f"{away}受讓" if side == "home" and probs[best] < 0.62 else
                   (f"{home}受讓" if side == "away" and probs[best] < 0.62 else
                    (f"{home}讓分" if side == "home" else f"{away}讓分" if side == "away" else "和局方向，讓分/受讓看受讓邊")),
                   "line": None, "note": "盤口線查不到，依預測分差方向估計，非官方線"}
    corners = None
    if sport in ("足球", "五人制足球"):
        est = round(8.5 + total_exp * 0.65, 1)
        corners = {"pick": "大角球" if est >= 9.9 else "小角球", "estimated_total": est,
                   "line": None, "note": "模型估算，非運彩官方角球盤口"}
    conf = int(round(max(25, min(85, probs[best] * 100))))
    periods = []
    if sport in ("足球", "五人制足球"):
        periods = [{"label": "上半場", "away": round(exp_away*0.45), "home": round(exp_home*0.45)},
                   {"label": "下半場", "away": max(0, round(exp_away)-round(exp_away*0.45)),
                    "home": max(0, round(exp_home)-round(exp_home*0.45))}]
    elif sport in ("籃球", "美式足球"):
        periods = [{"label": f"第{i}節", "away": round(exp_away/4), "home": round(exp_home/4)} for i in range(1, 5)]
    elif sport == "冰球":
        periods = [{"label": f"第{i}節", "away": round(exp_away/3), "home": round(exp_home/3)} for i in range(1, 4)]
    elif sport in ("網球", "排球", "飛鏢"):
        periods = [{"label": f"第{i}盤" if sport == "網球" else f"第{i}局",
                    "away": 6 if sport == "網球" and exp_away > exp_home else (4 if sport == "網球" else round(exp_away)),
                    "home": 6 if sport == "網球" and exp_home >= exp_away else (4 if sport == "網球" else round(exp_home))}
                   for i in (1, 2)]
    draw_note = ""
    if "draw" in prob:
        draw_note = f"和局機率 {prob['draw']*100:.1f}%，已逐場評估" + ("，為最高機率故選和局。" if side == "draw" else "，未高於選邊故不選和局。")
    trend = (f"預期得分 {exp_away:.1f}:{exp_home:.1f}（總分約 {total_exp:.1f}），"
             f"獨贏看{pick}（{probs[best]*100:.1f}%）"
             + (f"，大小分{total_pick['pick']}（門檻 {threshold}）" if total_pick else "")
             + f"，讓分/受讓看{spread_pick['pick']}。")
    reasoning = (f"GitHub 獨立運算：運彩賠率去水後三方機率 客 {prob.get('away',0)*100:.1f}%"
                 + (f"／和 {prob['draw']*100:.1f}%" if "draw" in prob else "")
                 + f"／主 {prob.get('home',0)*100:.1f}%，{draw_note}"
                 f"依球類基準與機率差推估預期得分 客 {exp_away:.1f}／主 {exp_home:.1f}，"
                 f"預計比分 {score}；大小分依預期總分 {total_exp:.1f} 相對門檻選邊；"
                 f"讓分/受讓依預測分差方向（盤口線查不到，非官方線）。"
                 f"資料基礎：僅運彩賠率去水機率＋球類基準，未查到可引用的公開戰績數字，"
                 f"資料不足、信心壓低，不宣稱有戰績數據分析。")
    return {"available": True, "pick": pick, "side": side, "odds": pick_odds,
            "confidence": conf, "period_scores": periods, "trend": trend,
            "reasoning": reasoning,
            "prob": round(probs[best], 4),
            "prob_away": round(prob.get("away", 0) * 100, 1),
            "prob_draw": round(prob["draw"] * 100, 1) if "draw" in prob else None,
            "prob_home": round(prob.get("home", 0) * 100, 1),
            "spread": spread_pick, "total": total_pick, "predicted_score": score,
            "expected_score": f"{exp_away:.1f}:{exp_home:.1f}", "corners": corners,
            "basis": "資料基礎：僅台灣運彩賠率去水機率＋球類基準預期得分，未查戰績數據，不宣稱有數據分析。"}


def cross_analyze(space_pred, gh):
    if not space_pred or not gh.get("available"):
        return {"status": "無法交叉", "note": "缺空間預測或 GitHub 無賠率可分析。"}
    pick = str(space_pred.get("pick") or "")
    space_side = "home" if pick.endswith("主勝") else ("away" if pick.endswith("客勝") else ("draw" if "和局" in pick else None))
    agree = space_side == gh["side"]
    space_prob = space_pred.get("winProb")
    diff = round(gh["prob"] * 100 - space_prob, 1) if isinstance(space_prob, (int, float)) else None
    return {"status": "共識" if agree else "分歧", "agree": agree,
            "space_side": space_side, "github_side": gh["side"],
            "prob_diff_pp": diff,
            "note": "兩邊同方向，列共識場次（信心加權呈現，實際效果靠對答案統計驗證，不保證提高勝率）。"
                    if agree else "兩邊方向不同，標出分歧，理由見兩邊各自說明。"}

def present_match(m: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    p = m.get("prediction") if isinstance(m.get("prediction"), dict) else None
    gh = github_analyze(m)
    return {
        "event_id": str(m["event_id"]),
        "event_id_note": m.get("event_id_note") or "",
        "sport": m.get("sport"), "league": m.get("league") or "",
        "country": m.get("country") or "",
        "commence_time": parse_dt(m["commence_time"]).isoformat(),
        "home_team": m["home_team"], "away_team": m["away_team"],
        "status": m.get("status") or "未開賽", "batch": m.get("batch") or "",
        "odds_snapshot": m.get("odds") or {},
        "spread_line_source": m.get("spread"), "total_line_source": m.get("total"),
        "has_space_prediction": bool(p),
        "prediction": p,
        "prediction_note": "" if p else "無空間預測（清單未帶 prediction，不自行編造）",
        "github_prediction": gh,
        "cross_analysis": cross_analyze(p, gh),
        "source": {"verified_taiwan_sportslottery": True,
                   "source_url": meta.get("source_url"),
                   "batch_id": meta.get("batch_id"), "fetched_at": meta.get("fetched_at")},
    }


def run() -> None:
    now = datetime.now(TAIPEI)
    slate = load_json(SLATE_PATH, {"matches": []})
    result = validate_slate(slate, now.strftime("%Y-%m-%d"))
    games = [present_match(m, result["meta"]) for m in result["matches"]]
    games.sort(key=lambda g: (g["commence_time"], g["sport"]))
    ok = result["status"] == "verified"
    payload = {
        "generated_at": now.isoformat(),
        "verification": {
            "status": result["status"], "note": result.get("note", ""),
            "checked_at": now.isoformat(), "verified_count": len(games),
            "rejected_count": len(result["rejected"]), "rejected": result["rejected"],
            "sports_counts": dict(Counter(g["sport"] for g in games)),
            "with_prediction_count": sum(1 for g in games if g["has_space_prediction"]),
            **result["meta"],
        },
        "trend_summary": slate.get("trend_summary") if ok else None,
        "accuracy_summary": slate.get("accuracy_summary") if ok else None,
        "graded_recent": slate.get("graded_recent") if ok else [],
        "uncertain": slate.get("uncertain") if ok else [],
        "cross_check": {"source": "The Odds API（國際莊家賠率，非台灣運彩）",
                        "enabled": os.getenv("ENABLE_ODDS_CROSSCHECK", "").lower() == "true",
                        "used_for_picks": False,
                        "note": "國際賠率不作為台灣運彩場次或賠率；本版預設不抓取。"},
        "cross_summary": {
            "consensus": sum(1 for g in games if g["cross_analysis"]["status"] == "共識"),
            "divergent": sum(1 for g in games if g["cross_analysis"]["status"] == "分歧"),
            "unavailable": sum(1 for g in games if g["cross_analysis"]["status"] == "無法交叉"),
            "note": "共識/分歧僅供篩選參考，不保證提高勝率；空間、GitHub、共識場次命中率靠之後對答案分別統計驗證。",
            "accuracy_tracking": {"space": None, "github": None, "consensus": None,
                                  "note": "結構已保留兩邊預測，尚無對答案統計，不編造歷史命中率。"},
        },
        "games": games,
    }
    save_json(LATEST_PATH, payload)
    if games and result["meta"].get("batch_id"):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(result["meta"]["batch_id"]))
        save_json(HISTORY_DIR / f"{safe}.json", payload)
    print(f"verification={result['status']} verified={len(games)} rejected={len(result['rejected'])}")


if __name__ == "__main__":
    run()
