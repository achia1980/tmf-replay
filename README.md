# TMF Replay｜微型臺指期貨離線重播

用 Python 重播 1 分鐘行情，檢查日夜盤分段、跨午夜交易日、假設成交與損益歸帳。這是原自用研究工具的獨立離線版，不是即時看盤介面。無券商 SDK、無 API、無網路呼叫、不送單。

## 快速開始

需要 Python 3.10 以上，不需第三方套件。內建行情由程式生成，只供驗證，不代表實際市場或績效。

```sh
python tmf_paper.py --demo --output report.json
python -m unittest -v
```

使用自備且有權使用的資料：CSV 欄位為 `timestamp,open,close`；時間戳為分鐘整點的 ISO 8601 格式（含 +08:00）。另備交易時段 JSON 陣列，各項含 `start`、`end`、`trade_date` 和 `session`（`day` 或 `night`）；日曆須為資料對應的實際交易時段，工具不會自動補休市日。行情缺漏時程式會停止，不會補值。手續費參數為單邊新臺幣金額。

```sh
python tmf_paper.py --bars bars.csv --calendar sessions.json --fee 15 --output report.json
```

## 限制

只支援假設成交，不模擬委託簿、流動性或保證金。成本、滑價及稅額是模型輸入或假設；跳空可能使模擬虧損超過停損門檻。不得將報表作為實單或券商對帳結果。

本專案採用 MIT 授權，詳見 LICENSE。
