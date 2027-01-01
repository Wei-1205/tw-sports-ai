# tw-sports-ai（台灣運彩清單核對版＋GitHub 獨立分析＋交叉對照）

每天台灣時間 00:00 / 12:00 由 GitHub Actions 執行，`data/tw_slate.json`
一更新也會自動觸發。結果寫入 `data/latest.json`，GitHub Pages 讀它顯示：
https://wei-1205.github.io/tw-sports-ai/

## 資料從哪來（重要）

- **台灣運彩場次只認 `data/tw_slate.json`**：由 Muse 凌晨/中午排程用使用者
  Chrome 讀 sportslottery.com.tw 當日賽事頁（日期篩選「今天」），逐場核對
  場次編號、中文隊名、開賽時間、賠率後匯出。
- **卡片預測結果是 GitHub 程式獨立運算**：運彩賠率去水機率 +
  **免費體育 API 真實戰績**（`scripts/data_sources.py`）。只連官方/知名
  公開安全來源：ESPN 公開 API、TheSportsDB、NHL 官方 Web API、
  MLB Stats API、OpenLigaDB（德國足球）；football-data.org 只讀環境
  變數 `FOOTBALL_DATA_KEY`，沒設定自動跳過，token 不進 repo。
  逐場依球類查本季/近況戰績、場均得失、連勝連敗、主客場（API 有什麼
  用什麼），數字實際進入機率調整與預期得分，理由引用具體數字並標來源。
- **配對方式**：清單每場可帶 `away_team_en`/`home_team_en`/`league_key`；
  沒有時用內建隊名對照表（NBA/NHL/MLB/五大聯賽/亞洲常見隊伍）與空間
  查證紀錄的英文名線索，再驗證 API 回傳名稱相似度。青年隊（U17 等）
  不以成年隊數據冒充；配不到就逐場標查過哪些來源、資料不足、信心壓低，
  不亂配、不編造。中文名配不到的冷門聯賽會標資料不足，這是已知限制。
  TheSportsDB 免費版近況常只有近 1 場，樣本少時機率調整幅度自動縮小。
- **空間預測只作交叉對照**：排程匯出帶入空間 `prediction`，頁面逐場
  並列空間 vs GitHub，標示共識/分歧與機率差。共識/分歧僅供篩選參考，
  **不保證提高勝率**。
- **準確度只用 GitHub 自己的數據統計**：每批 GitHub 預測存
  `data/history/`，程式之後執行時用免費 API 查已結束場次實際比分
  （足球角球查得到才計）逐項對答案，結果存 `data/github_grades.json`；
  累計/近7天/近28天/今日五項、依球類、依信心區間都由 GitHub 歷史
  紀錄計算，**不使用空間準確度數字**。查不到實際比分標查不到、
  不計分母（每場最多查 30 次）；尚無樣本顯示 0/0 累積中。
- The Odds API 是國際莊家賠率，**不是台灣運彩資料**，不拿它當場次或
  賠率（預設不抓取）。
- 沒有清單、清單不是今天的、或核對不過：輸出 0 場並標明原因，
  不產生示範資料。清單缺 `prediction` 時標「無空間預測」，不編造。

## tw_slate.json 格式（schema_version 2）

頂層：`schema_version=2`、`source="taiwan_sportslottery"`、
`source_url`（sportslottery.com.tw）、`verified_date`、`date_filter_label="今天"`、
`batch_id`、`batch_label`（凌晨/中午批次）、`window`、`fetched_at`、
`exported_at`、`scope_note`、`sports_present`（只能列實際存入 `matches`
出現的球類）、`expected_count`（等於 `matches` 筆數）、`matches`。
（舊版 `trend_summary`/`accuracy_summary`/`graded_recent`/`uncertain`
空間欄位不再需要，頁面不顯示空間準確度。）

每場 `matches[]`：`event_id`、`sport`、`league`、`country`、`home_team`、
`away_team`（逐字運彩中文名）、`away_team_en`/`home_team_en`/`league_key`
（英文隊名/聯賽代碼，幫助 GitHub 配對免費 API，查不到填空字串）、
`commence_time`（ISO +08:00）、
`odds{home,draw,away}`（沒開填 null）、`spread`/`total`（查不到填 null）、
`status`（未開賽/已開賽待對答案）、`batch`，以及空間完整預測 `prediction`：
`pick/market/odds/winProb/confidence/probAway/probDraw/probHome`、
`spreadPick/spreadLine/spreadProb/spreadConfidence/spreadReasoning`、
`totalPick/totalLine/totalThreshold/totalProb/totalConfidence/totalReasoning`、
`predictedScore/altScores/periodScores`、
`cornersPick/cornersPred/cornersLine/cornersProb/cornersConfidence/cornersReasoning`、
`trend/reasoning/source/sourceUrls/league/gradeStatus/result` 等。

核對規則：來源/日期篩選/`expected_count`/`sports_present` 不一致整批拒絕；
每場缺編號、編號重複、隊名無中文、開賽日期晚於核對日期逐場拒絕
（昨日場次須標示待對答案才容納），原因列在 `verification.rejected`。

## 頁面顯示什麼

核對狀態與批次資訊、交叉分析統計（共識/分歧場數）、GitHub 資料來源
覆蓋（兩隊/一隊/查不到場數與實際用到來源）、信心排名前 5、
賽後準確度摘要（**GitHub 自己統計**：累計/近7天/近28天/今日五項、
依球類、依信心區間）、依球類分類的逐場卡片（國家/聯賽、時間、
場次編號、賠率、GitHub 獨立分析與資料來源區塊、交叉結論、
空間對照預測）、GitHub 已核查完成與查不到/不確定清單。
空間讀不到的欄位標「查不到」。

## 怎麼檢查執行是否正確

1. Actions 最新一次綠勾，log 最後一行 `verification=verified verified=N rejected=M`。
2. `data/latest.json` 的 `verification`：status、日期、批次、各球類場數、
   含空間預測場數；`cross_summary` 看共識/分歧場數。
3. 抽查 2–3 場隊名/時間/賠率/空間預測與運彩頁及運彩分析空間比對
   （賠率跟 `fetched_at` 當時比）。
4. status 是 empty/stale/rejected 代表無可信清單，顯示 0 場是正確行為。

準確度由本 repo 用免費 API 查實際比分自行對答案（`data/github_grades.json`），
不使用空間數字；查不到的場次不計分母。
