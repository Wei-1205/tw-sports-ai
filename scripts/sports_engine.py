"""台灣運彩清單核對版（GitHub 獨立分析版）。

原則：
- 只分析 data/tw_slate.json 裡核對過的台灣運彩清單；卡片預測為 GitHub
  程式獨立運算：運彩賠率去水機率 + 免費體育 API 真實戰績
  （ESPN/TheSportsDB/NHL/MLB/OpenLigaDB，見 data_sources.py）。
- 空間 prediction 只作交叉對照；準確度統計只用 GitHub 自己預測對答案，
  不使用空間準確度數字。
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

import data_sources as ds

TAIPEI = ZoneInfo("Asia/Taipei")
DATA_DIR = Path("data")
SLATE_PATH = DATA_DIR / "tw_slate.json"
LATEST_PATH = DATA_DIR / "latest.json"
HISTORY_DIR = DATA_DIR / "history"
GRADES_PATH = DATA_DIR / "github_grades.json"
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


def _strength(s):
    if not s or not s.get("games"):
        return None
    g = s["games"]
    winrate = ((s.get("wins") or 0) + 0.5 * (s.get("draws") or 0)) / g
    tot = max(0.1, (s.get("avg_for") or 0) + (s.get("avg_against") or 0))
    diff_norm = ((s.get("avg_for") or 0) - (s.get("avg_against") or 0)) / tot
    # 樣本越少權重越低（TheSportsDB 免費版常只有近1場）
    sample_w = min(1.0, g / 8)
    return (winrate - 0.5) * sample_w + diff_norm * 0.5 * sample_w


def github_analyze(m, data=None):
    """GitHub 獨立分析：賠率去水機率 + 免費 API 真實戰績調整。
    查到數據就引用數字進理由；查不到逐場標查過來源、資料不足、信心壓低。"""
    home, away, sport = m["home_team"], m["away_team"], m.get("sport")
    odds = m.get("odds") or {}
    sides = [("away", f"{away}客勝", odds.get("away")), ("draw", "和局", odds.get("draw")),
             ("home", f"{home}主勝", odds.get("home"))]
    avail = [(k, label, o) for k, label, o in sides if valid_odds(o)]
    if not avail:
        return {"available": False, "note": "清單未顯示獨贏賠率（未開/鎖盤），GitHub 無法獨立分析，不編造。",
                "data_sources": _data_block(data)}
    probs_list = remove_vig([o for _, _, o in avail])
    prob = {avail[i][0]: probs_list[i] for i in range(len(avail))}
    odds_prob = dict(prob)
    # --- 免費 API 戰績調整 ---
    data = data or {"status": "none", "checked_sources": [], "notes": [], "away": None, "home": None}
    sa, sh = _strength(data.get("away")), _strength(data.get("home"))
    shift = 0.0
    if sa is not None and sh is not None:
        sample_cap = 0.03 + 0.09 * min(1.0, min(data["away"]["games"], data["home"]["games"]) / 8)
        shift = max(-sample_cap, min(sample_cap, (sa - sh) * 0.25))
    elif sa is not None:
        shift = max(-0.06, min(0.06, sa * 0.2))
    elif sh is not None:
        shift = max(-0.06, min(0.06, -sh * 0.2))
    if shift and "away" in prob and "home" in prob:
        prob["away"] = max(0.02, prob["away"] + shift)
        prob["home"] = max(0.02, prob["home"] - shift)
        total_p = sum(prob.values())
        prob = {k: v / total_p for k, v in prob.items()}
    probs = [prob[k] for k, _, _ in avail]
    best = max(range(len(avail)), key=lambda i: probs[i])
    side, pick, pick_odds = avail[best][0], avail[best][1], avail[best][2]
    base_away, base_home = SPORT_BASELINE.get(sport, (1.2, 1.3))
    edge = prob.get("home", 0) - prob.get("away", 0)
    edge_factor = 0.25 if sport in ("籃球", "美式足球") else 0.55
    exp_away = max(0.0, base_away * (1 - edge * edge_factor))
    exp_home = max(0.0, base_home * (1 + edge * edge_factor))
    # 場均得失進預期得分（樣本權重）
    da, dh = data.get("away"), data.get("home")
    if da and dh:
        w = min(0.6, min(da["games"], dh["games"]) / 10)
        exp_away = exp_away * (1 - w) + ((da["avg_for"] + dh["avg_against"]) / 2) * w
        exp_home = exp_home * (1 - w) + ((dh["avg_for"] + da["avg_against"]) / 2) * w
    elif da or dh:
        s = da or dh
        w = min(0.3, s["games"] / 20)
        if da:
            exp_away = exp_away * (1 - w) + da["avg_for"] * w
        else:
            exp_home = exp_home * (1 - w) + dh["avg_for"] * w
    if sport in ("足球", "五人制足球", "冰球", "棒球"):
        score = f"{round(exp_away)}:{round(exp_home)}"
    elif sport in ("網球", "排球", "飛鏢"):
        score = "2:0" if exp_away > exp_home + 0.35 else ("0:2" if exp_home > exp_away + 0.35 else "2:1" if exp_away >= exp_home else "1:2")
    else:
        score = f"{round(exp_away)}:{round(exp_home)}"
    # 預計比分方向與獨贏選邊一致化（足球/冰球等低比分）
    if sport in ("足球", "五人制足球", "冰球", "棒球"):
        a_s, h_s = (int(x) for x in score.split(":"))
        if side == "away" and a_s <= h_s:
            a_s = h_s + 1
        elif side == "home" and h_s <= a_s:
            h_s = a_s + 1
        elif side == "draw" and a_s != h_s:
            a_s = h_s = max(a_s, h_s)
        score = f"{a_s}:{h_s}"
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
    data_bonus = {"both": 4, "one": 2, "none": -8}.get(data.get("status"), -8)
    conf = int(round(max(25, min(88, probs[best] * 100 + data_bonus))))
    periods = []
    if sport in ("足球", "五人制足球"):
        a_s, h_s = (int(x) for x in score.split(":"))
        periods = [{"label": "上半場", "away": round(a_s*0.45), "home": round(h_s*0.45)},
                   {"label": "下半場", "away": a_s-round(a_s*0.45), "home": h_s-round(h_s*0.45)}]
    elif sport in ("籃球", "美式足球"):
        periods = [{"label": f"第{i}節", "away": round(exp_away/4), "home": round(exp_home/4)} for i in range(1, 5)]
    elif sport == "冰球":
        a_s, h_s = (int(x) for x in score.split(":"))
        periods = [{"label": f"第{i}節", "away": round(a_s/3), "home": round(h_s/3)} for i in range(1, 4)]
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
    # --- 理由：引用真實數字或誠實標資料不足 ---
    cited = []
    for s_ in (da, dh):
        if s_:
            cited.append(ds.fmt_summary(s_["team_en"], s_, s_["source"]))
    checked = "、".join(data.get("checked_sources") or []) or "無（青年隊或無英文名對照）"
    if cited:
        data_text = "免費 API 戰績：" + "；".join(cited) + "。"
        if abs(shift) >= 0.001:
            data_text += f"戰績強度差使客勝機率調整 {shift*100:+.1f} 個百分點（賠率去水客 {odds_prob.get('away',0)*100:.1f}%／主 {odds_prob.get('home',0)*100:.1f}%）。"
        if data.get("status") == "one":
            data_text += "只有一邊查到戰績，另一邊資料不足，信心保守。"
        basis = f"資料基礎：台灣運彩賠率去水機率＋{'、'.join(data.get('sources_used') or [])} 真實戰績（查過：{checked}）。"
    else:
        notes = "；".join(data.get("notes") or [])
        data_text = f"免費 API 查過 {checked}，查不到可配對的公開戰績數字（{notes}），資料不足、信心壓低，不編造戰績。"
        basis = f"資料基礎：台灣運彩賠率去水機率＋球類基準；免費 API 查過 {checked} 無可配對戰績，資料不足。"
    reasoning = (f"GitHub 獨立運算：{data_text}"
                 f"三方機率 客 {prob.get('away',0)*100:.1f}%"
                 + (f"／和 {prob['draw']*100:.1f}%" if "draw" in prob else "")
                 + f"／主 {prob.get('home',0)*100:.1f}%，{draw_note}"
                 f"預期得分 客 {exp_away:.1f}／主 {exp_home:.1f}，預計比分 {score}；"
                 f"大小分依預期總分 {total_exp:.1f} 相對門檻選邊；"
                 f"讓分/受讓依預測分差方向（盤口線查不到，非官方線）。")
    return {"available": True, "pick": pick, "side": side, "odds": pick_odds,
            "confidence": conf, "period_scores": periods, "trend": trend,
            "reasoning": reasoning,
            "prob": round(probs[best], 4),
            "prob_away": round(prob.get("away", 0) * 100, 1),
            "prob_draw": round(prob["draw"] * 100, 1) if "draw" in prob else None,
            "prob_home": round(prob.get("home", 0) * 100, 1),
            "spread": spread_pick, "total": total_pick, "predicted_score": score,
            "expected_score": f"{exp_away:.1f}:{exp_home:.1f}", "corners": corners,
            "basis": basis, "data_sources": _data_block(data)}


def _data_block(data):
    data = data or {}
    def side_block(s):
        if not s:
            return None
        return {"team_en": s.get("team_en"), "league": s.get("league"),
                "source": s.get("source"), "games": s.get("games"),
                "wins": s.get("wins"), "draws": s.get("draws"), "losses": s.get("losses"),
                "avg_for": s.get("avg_for"), "avg_against": s.get("avg_against"),
                "streak": s.get("streak"), "summary": ds.fmt_summary(s["team_en"], s, s["source"])}
    return {"status": data.get("status", "none"),
            "checked_sources": data.get("checked_sources") or [],
            "sources_used": data.get("sources_used") or [],
            "away_en": data.get("away_en", ""), "home_en": data.get("home_en", ""),
            "away": side_block(data.get("away")), "home": side_block(data.get("home")),
            "notes": data.get("notes") or []}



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
    if os.getenv("TW_DISABLE_API", "").lower() == "true":
        data = {"status": "none", "checked_sources": [], "notes": ["API 已停用（測試模式）"],
                "away": None, "home": None, "away_en": "", "home_en": "", "sources_used": []}
    else:
        try:
            data = ds.fetch_match_data(m)
        except Exception:
            data = {"status": "none", "checked_sources": [], "notes": ["API 查詢失敗"],
                    "away": None, "home": None, "away_en": "", "home_en": "", "sources_used": []}
    gh = github_analyze(m, data)
    return {
        "event_id": str(m["event_id"]),
        "event_id_note": m.get("event_id_note") or "",
        "sport": m.get("sport"), "league": m.get("league") or "",
        "country": m.get("country") or "",
        "commence_time": parse_dt(m["commence_time"]).isoformat(),
        "home_team": m["home_team"], "away_team": m["away_team"],
        "away_team_en": data.get("away_en", ""), "home_team_en": data.get("home_en", ""),
        "league_key": m.get("league_key") or "",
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


# ---------- GitHub 自己對答案與準確度（不使用空間數字） ----------
CATS = ("direction", "total", "spread", "corners", "score")


def _grade_one(game, result):
    gh = game.get("github_prediction") or {}
    if not gh.get("available") or not result:
        return {c: None for c in CATS}
    a, h = result["away_score"], result["home_score"]
    actual_side = "away" if a > h else ("home" if h > a else "draw")
    out = {"direction": gh.get("side") == actual_side}
    tot = gh.get("total")
    if tot and tot.get("threshold") is not None:
        actual_total = a + h
        out["total"] = None if actual_total == tot["threshold"] else (
            (actual_total > tot["threshold"]) == (tot["pick"] == "大分"))
    else:
        out["total"] = None
    # 讓分/受讓：依預測比分分差判定（盤口線查不到時的既定規則）
    try:
        pa, ph = (float(x) for x in str(gh.get("predicted_score")).split(":"))
        pick_text = (gh.get("spread") or {}).get("pick", "")
        if game["away_team"] in pick_text:
            margin_pred, margin_actual = pa - ph, a - h
        elif game["home_team"] in pick_text:
            margin_pred, margin_actual = ph - pa, h - a
        else:
            margin_pred = margin_actual = None
        if margin_pred is None:
            out["spread"] = None
        elif "受讓" in pick_text:
            out["spread"] = margin_actual >= -abs(margin_pred) if margin_pred < 0 else margin_actual >= 0 or abs(margin_actual) <= abs(margin_pred)
        else:
            out["spread"] = margin_actual > abs(margin_pred)
    except (ValueError, AttributeError):
        out["spread"] = None
    corners = gh.get("corners")
    if corners and result.get("corners_total") is not None:
        out["corners"] = (result["corners_total"] >= 9.9) == (corners["pick"] == "大角球")
    else:
        out["corners"] = None
    out["score"] = str(gh.get("predicted_score")) == f"{int(a)}:{int(h)}"
    return out


def update_grades(now, current_games):
    """掃歷史檔 + 本批已開賽場次，用免費 API 查實際比分對答案。
    查不到標查不到、不計分母；每場最多查 30 次。回傳 grades dict。"""
    grades = load_json(GRADES_PATH, {})
    if not isinstance(grades, dict):
        grades = {}
    seen_games = {}
    if HISTORY_DIR.exists():
        for f in sorted(HISTORY_DIR.glob("*.json")):
            try:
                payload = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            for g in payload.get("games") or []:
                seen_games[str(g.get("event_id"))] = g
    for g in current_games:
        seen_games[str(g.get("event_id"))] = g
    from datetime import timedelta
    for eid, g in seen_games.items():
        gh = g.get("github_prediction") or {}
        if not gh.get("available"):
            continue
        start = parse_dt(g.get("commence_time"))
        if start is None or start > now - timedelta(hours=2):
            continue
        rec = grades.get(eid) or {"attempts": 0}
        if rec.get("actual_score") or rec.get("attempts", 0) >= 30:
            grades[eid] = rec
            continue
        if os.getenv("TW_DISABLE_API", "").lower() == "true":
            continue
        rec["attempts"] = rec.get("attempts", 0) + 1
        rec.update({"date": start.strftime("%Y-%m-%d"), "sport": g.get("sport"),
                    "away_team": g.get("away_team"), "home_team": g.get("home_team"),
                    "commence_time": g.get("commence_time"),
                    "confidence": gh.get("confidence"), "pick": gh.get("pick"),
                    "predicted_score": gh.get("predicted_score"),
                    "checked_at": now.isoformat()})
        away_en = g.get("away_team_en") or (gh.get("data_sources") or {}).get("away_en", "")
        home_en = g.get("home_team_en") or (gh.get("data_sources") or {}).get("home_en", "")
        try:
            result = ds.find_result(g.get("sport"), away_en, home_en,
                                    start.strftime("%Y-%m-%d"), g.get("league_key") or "")
        except Exception:
            result = None
        if result:
            rec["actual_score"] = f"{int(result['away_score'])}:{int(result['home_score'])}"
            rec["actual_corners"] = result.get("corners_total")
            rec["result_source"] = result.get("source")
            rec["graded"] = _grade_one(g, result)
        else:
            rec["graded"] = {c: None for c in CATS}
            rec["note"] = "查不到實際比分（免費 API 無此場結果），不計入準確度分母"
        grades[eid] = rec
    save_json(GRADES_PATH, grades)
    return grades


def _cat_stats(records):
    out = {}
    for c in CATS:
        vals = [(r.get("graded") or {}).get(c) for r in records]
        vals = [v for v in vals if v is not None]
        out[c] = {"hit": sum(1 for v in vals if v), "graded": len(vals),
                  "accuracy": round(sum(1 for v in vals if v) / len(vals) * 100, 1) if vals else None}
    return out


def github_accuracy(grades, today):
    from datetime import date, timedelta
    records = [r for r in grades.values() if r.get("actual_score")]
    uncertain = [r for r in grades.values() if not r.get("actual_score")]
    def within(days):
        cutoff = (date.fromisoformat(today) - timedelta(days=days - 1)).isoformat()
        return [r for r in records if (r.get("date") or "") >= cutoff]
    def direction(recs):
        vals = [(r.get("graded") or {}).get("direction") for r in recs]
        vals = [v for v in vals if v is not None]
        return {"hit": sum(1 for v in vals if v), "graded": len(vals),
                "accuracy": round(sum(1 for v in vals if v) / len(vals) * 100, 1) if vals else None,
                "uncertain": len(uncertain)}
    by_sport = []
    for sport in sorted({r.get("sport") for r in records if r.get("sport")}):
        recs = [r for r in records if r.get("sport") == sport]
        by_sport.append({"sport": sport, "matches": len(recs),
                         "uncertain": sum(1 for r in uncertain if r.get("sport") == sport),
                         "categories": _cat_stats(recs)})
    by_conf = []
    for lo, hi in ((0, 54), (55, 64), (65, 74), (75, 100)):
        recs = [r for r in records if isinstance(r.get("confidence"), (int, float))
                and lo <= r["confidence"] <= hi]
        d = direction(recs)
        by_conf.append({"label": f"信心 {lo}-{hi}", **d})
    return {
        "source": "GitHub 自己預測對答案（免費 API 查實際比分），不使用空間準確度",
        "graded_matches": len(records), "uncertain_matches": len(uncertain),
        "cumulative_categories": _cat_stats(records),
        "last7": direction(within(7)), "last28": direction(within(28)),
        "last7_categories": _cat_stats(within(7)),
        "last28_categories": _cat_stats(within(28)),
        "today_categories": _cat_stats([r for r in records if r.get("date") == today]),
        "by_sport_cumulative": by_sport, "by_confidence": by_conf,
        "note": "尚無已對答案樣本（0/0），累積中；查不到實際比分的場次不計入分母、不編造。"
                if not records else "查不到實際比分的場次不計入分母、不編造。",
    }


def run() -> None:
    now = datetime.now(TAIPEI)
    slate = load_json(SLATE_PATH, {"matches": []})
    result = validate_slate(slate, now.strftime("%Y-%m-%d"))
    games = [present_match(m, result["meta"]) for m in result["matches"]]
    games.sort(key=lambda g: (g["commence_time"], g["sport"]))
    ok = result["status"] == "verified"
    grades = update_grades(now, games)
    gh_accuracy = github_accuracy(grades, now.strftime("%Y-%m-%d"))
    graded_list = sorted([r for r in grades.values() if r.get("actual_score")],
                         key=lambda r: r.get("commence_time") or "", reverse=True)[:50]
    uncertain_list = sorted([r for r in grades.values() if not r.get("actual_score")],
                            key=lambda r: r.get("commence_time") or "", reverse=True)[:50]
    coverage = Counter((g["github_prediction"].get("data_sources") or {}).get("status", "none")
                       for g in games if g["github_prediction"].get("available"))
    sources_used = Counter(s for g in games
                           for s in ((g["github_prediction"].get("data_sources") or {}).get("sources_used") or []))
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
        "github_accuracy_summary": gh_accuracy,
        "graded_recent": graded_list,
        "uncertain": uncertain_list,
        "data_coverage": {"both": coverage.get("both", 0), "one": coverage.get("one", 0),
                          "none": coverage.get("none", 0),
                          "sources_used": dict(sources_used),
                          "note": "both=兩隊都查到免費 API 戰績，one=一隊，none=查不到（資料不足、信心壓低）"},
        "cross_check": {"source": "The Odds API（國際莊家賠率，非台灣運彩）",
                        "enabled": os.getenv("ENABLE_ODDS_CROSSCHECK", "").lower() == "true",
                        "used_for_picks": False,
                        "note": "國際賠率不作為台灣運彩場次或賠率；本版預設不抓取。"},
        "cross_summary": {
            "consensus": sum(1 for g in games if g["cross_analysis"]["status"] == "共識"),
            "divergent": sum(1 for g in games if g["cross_analysis"]["status"] == "分歧"),
            "unavailable": sum(1 for g in games if g["cross_analysis"]["status"] == "無法交叉"),
            "note": "共識/分歧僅供篩選參考，不保證提高勝率；空間、GitHub、共識場次命中率靠之後對答案分別統計驗證。",
            "accuracy_tracking": {"github_graded_matches": gh_accuracy["graded_matches"],
                                  "note": "準確度只統計 GitHub 自己預測（見 github_accuracy_summary），不使用空間數字；共識命中率待樣本累積。"},
        },
        "games": games,
    }
    save_json(LATEST_PATH, payload)
    if games and result["meta"].get("batch_id"):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(result["meta"]["batch_id"]))
        save_json(HISTORY_DIR / f"{safe}.json", payload)
    ds.save_cache()
    print(f"verification={result['status']} verified={len(games)} rejected={len(result['rejected'])}")


if __name__ == "__main__":
    run()
