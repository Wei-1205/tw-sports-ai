# tw-sports-ai（台灣運彩清單核對版＋空間同步＋交叉分析）

每天台灣時間 00:00 / 12:00 由 GitHub Actions 執行，`data/tw_slate.json`
一更新也會自動觸發。結果寫入 `data/latest.json`，GitHub Pages 讀它顯示：
https://wei-1205.github.io/tw-sports-ai/

## 資料從哪來（重要）

- **台灣運彩場次只認 `data/tw_slate.json`**：由 Muse 凌晨/中午排程用使用者
  Chrome 讀 sportslottery.com.tw 當日賽事頁（日期篩選「今天」），逐場核對
  場次編號、中文隊名、開賽時間、賠率後匯出。
- **預測內容與 Muse「運彩分析」空間同步**：排程匯出時一併帶入空間該批
  完整預測（每場 `prediction`）與賽後準確度摘要（`accuracy_summary`），
  頁面顯示方式/欄位與空間一樣豐富不精簡；空間預測只放在交叉分析對照區，不冒充 GitHub 結果。
- **卡片預測結果是 GitHub 程式獨立運算**（獨贏/讓分/大小分/預計比分/分節/角球/信心/趨勢理由），再與空間交叉比對：只用清單運彩賠率去水機率＋球類基準
  預期得分，逐場給獨贏/讓分/大小分/預計比分/足球角球；理由明說資料
  基礎，未查戰績不假裝有數據。頁面逐場並列空間 vs GitHub，標示
  共識/分歧與機率差，頁首統計共識/分歧場數。
  共識/分歧僅供篩選參考，**不保證提高勝率**；空間、GitHub、共識場次
  命中率靠之後對答案分別統計驗證（`latest.json` 與歷史檔保留兩邊預測）。
- The Odds API 是國際莊家賠率，**不是台灣運彩資料**，不拿它當場次或
  賠率（預設不抓取）。
- 沒有清單、清單不是今天的、或核對不過：輸出 0 場並標明原因，
  不產生示範資料。清單缺 `prediction` 時標「無空間預測」，不編造。

## tw_slate.json 格式（schema_version 2）

頂層：`schema_version=2`、`source="taiwan_sportslottery"`、
`source_url`（sportslottery.com.tw）、`verified_date`、`date_filter_label="今天"`、
`batch_id`、`batch_label`（凌晨/中午批次）、`window`、`fetched_at`、
`exported_at`、`scope_note`、`sports_present`（只能列實際存入 `matches`
出現的球類）、`expected_count`（等於 `matches` 筆數）、`trend_summary`、
`accuracy_summary`、`matches`、`graded_recent`（已核查完成）、
`uncertain`（查不到/不確定，後兩者不計入 `expected_count`）。

每場 `matches[]`：`event_id`、`sport`、`league`、`country`、`home_team`、
`away_team`（逐字運彩中文名）、`commence_time`（ISO +08:00）、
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

核對狀態與批次資訊、交叉分析統計（共識/分歧場數）、本批趨勢摘要、
信心排名前 5、賽後準確度摘要（累計/近7天/近28天五項、依球類、依信心
區間、週報）、依球類分類的逐場卡片（國家/聯賽、時間、場次編號、賠率、
空間獨贏/讓分/大小分/預計比分/分節/角球/趨勢/理由全文/數據來源、
GitHub 獨立分析、交叉結論）、已核查完成與查不到/不確定清單。
空間讀不到的欄位標「查不到」。

## 怎麼檢查執行是否正確

1. Actions 最新一次綠勾，log 最後一行 `verification=verified verified=N rejected=M`。
2. `data/latest.json` 的 `verification`：status、日期、批次、各球類場數、
   含空間預測場數；`cross_summary` 看共識/分歧場數。
3. 抽查 2–3 場隊名/時間/賠率/空間預測與運彩頁及運彩分析空間比對
   （賠率跟 `fetched_at` 當時比）。
4. status 是 empty/stale/rejected 代表無可信清單，顯示 0 場是正確行為。

準確率結算以 Muse「運彩分析」空間對答案為準，本 repo 不自行亂對帳。
