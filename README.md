# tw-sports-ai（台灣運彩清單核對版）

每天台灣時間 00:00 / 12:00 由 GitHub Actions 執行，`data/tw_slate.json`
一更新也會自動觸發。結果寫入 `data/latest.json`，GitHub Pages 讀它顯示。

## 資料從哪來（重要）

- **台灣運彩場次只認 `data/tw_slate.json`**：由 Muse 凌晨/中午排程用使用者
  Chrome 讀 sportslottery.com.tw 當日賽事頁（日期篩選「今天」），逐場核對
  場次編號、中文隊名、開賽時間、賠率後匯出。
- The Odds API 是國際莊家賠率，**不是台灣運彩資料**，本版不拿它當場次或
  賠率（預設不抓取），`ODDS_API_KEY` 可留著不用。
- 沒有清單、清單不是今天的、或核對不過：輸出 0 場並在
  `latest.json` 的 `verification` 標明原因，不產生示範資料。

## tw_slate.json 格式

```json
{
  "schema_version": 1,
  "source": "taiwan_sportslottery",
  "source_url": "https://www.sportslottery.com.tw/sportsbook/daily-coupons",
  "verified_date": "2027-01-01",
  "date_filter_label": "今天",
  "batch_id": "2027-01-01-noon",
  "window": "12:00-23:59",
  "fetched_at": "2027-01-01T12:05:00+08:00",
  "sports_present": ["足球", "籃球"],
  "expected_count": 2,
  "matches": [
    {
      "event_id": "運彩場次編號",
      "sport": "足球",
      "league": "聯賽名稱",
      "country": "國家",
      "home_team": "運彩中文主隊名",
      "away_team": "運彩中文客隊名",
      "commence_time": "2027-01-01T19:00:00+08:00",
      "odds": {"home": 1.85, "draw": 3.20, "away": 3.80},
      "spread": {"line": -0.5, "home_odds": 1.90, "away_odds": 1.80},
      "total": {"line": 2.5, "over_odds": 1.85, "under_odds": 1.85}
    }
  ]
}
```

`odds` 任一邊沒開就填 `null`；`spread` / `total` 查不到就填 `null`，
程式會標「盤口線查不到」，不編造。足球角球/比分是模型估算，
卡片上會標明非運彩盤口。

核對規則：來源網址必須是 sportslottery.com.tw、日期篩選必須是「今天」、
`expected_count` 與 `sports_present` 必須與清單一致（整批拒絕）；
每場必須有場次編號（不重複）、中文隊名、開賽日期等於核對日期
（逐場拒絕，原因列在 `verification.rejected`）。

## 怎麼檢查執行是否正確

1. GitHub repo → Actions → Daily Sports AI Batch：最新一次要是綠勾，
   點進去看 log 最後一行 `verification=... verified=N rejected=M`。
2. 開 `data/latest.json` 看 `verification`：`status` 應為 `verified`，
   `verified_date` 是今天、`fetched_at` 是這批讀取時間、
   `batch_id` 對得上凌晨/中午批次、`sports_counts` 各球類場數。
3. 抽查 2–3 場：`event_id`、中文隊名、開賽時間、`source.odds_snapshot`
   跟台灣運彩頁面當下顯示比對（賠率會浮動，要跟 `fetched_at` 當時比）。
4. `rejected` 有東西就看原因；`status` 是 `empty`/`stale`/`rejected`
   代表這批沒有可信清單，頁面顯示 0 場是正確行為，不是程式壞掉。
5. Pages 網頁上方會顯示核對狀態、批次、讀取時間與通過/拒絕場數，
   每張卡片有場次編號與「已核對台灣運彩」標籤。

準確率結算不在這個 repo 自行判定（避免用國際賽果亂對帳），
以 Muse「運彩分析」空間的對答案為準。
