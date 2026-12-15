# 評分與更新規則

## 目標
近 7 天 AI 相關新聞逐件評分，判讀對 AI 股與台股的利多／利空方向與強度。

## 分類
1. 財報與資金流：財報、營收、訂單、法人買賣超、融資與付款條件。
2. AI 資料中心建設：建廠、電力、融資、雲端業者資本支出與延遲。
3. 各國金融體系：央行政策、利率、匯率、信用利差、債券與 CDS。
4. 重大政治人物與政策：出口管制、關稅、聽證、政府投資與政治人物言論（分清個人意見與正式決策）。

## 評分（-5 ～ +5）
- ±3.5～5：足以改變產業或大盤方向的重大事件。
- ±2.5～3.5：龍頭財報、重大融資、明確政策轉向。
- ±1～2.5：一般財報、訂單、利率與資金面消息。
- ±0.4～1：影響有限或間接的消息。
- -0.3～+0.3：中性。
- 未經官方證實的傳聞要標明，分數保守處理。
- 整體與分類分數 = 該範圍事件平均；利多 > +0.3、利空 < -0.3、其餘中性。

## 來源
台灣媒體、鉅亨網、PTT 股票板、BBC、CNN、Reuters、Bloomberg、WSJ、FT、CNBC、Nikkei、
各國政府網站、政治人物社群官方帳號。外電譯成繁體中文，保留原文連結。

## 免費自動更新
`update_data.py` 每 30 分鐘由 GitHub Actions 執行：抓 Google News RSS（免金鑰）、
關鍵字規則初評、去重、只留近 7 天，寫回 `data.json`。
全程免費，不使用付費 API，不需要任何個人資訊。
規則初評只是「先上看板」，深度判讀（摘要與 rationale）再人工或由 AI 修訂。

## 資料格式（data.json）
- `updated_at`：台北時間字串；`range`：涵蓋日期。
- `headline`：本週一句話判讀；`category_notes`：四分類各一句。
- `events[]`：id、date、title、summary、rationale、category、score、companies[]、source、url。
- `stance`：台股／美股 label 與 text；`market`：金價與 USD/TWD（value、change7d、series、note）。
- `sectors[]`：個股／基金／ETF 傾向；`watchlist[]`：後續觀察重點。
