# AX-4060 連線程式

Windows 桌面接收程式，沿用 AE-4020 接收器的結果列表、完整報告檢視、連線紀錄，以及 JSONL／文字報告／原始封包保存方式。AX-4060 以 Ethernet XPORT 傳輸時使用 AX-4030 標準格式；儀器作 TCP server，電腦程式連線至儀器固定 TCP port 28000。

## 建置與啟動

需要 Windows 與 Python 3.10 或更新版本。從本資料夾執行：

```powershell
& .\05_打包設定\建立桌面版.ps1
```

執行檔會產生於 `03_應用程式`。原始碼可用 `01_程式\啟動連線程式.cmd` 啟動。

## 使用方式

在儀器外部輸出設定中開啟 Ethernet，輸出格式選 AX-4030 format，確認 XPORT 已設定好 IP；儀器的通訊埠固定為 28000。於程式「連線設定」輸入儀器 IP，按「開始接收」。儀器與電腦須在可互通的網路中，且防火牆允許連線。

AX-4060 的 Ethernet 訊息以 SOH 開始、EOT 結束，整筆訊息傳送；程式會解析 H/P/O/R/L 記錄，並依規格對完整訊息回覆 ACK+EOT，格式錯誤時回覆 NAK+EOT。接收器保存檢驗結果，不建立病患／測試訂單。若儀器啟用要求主機回覆檢驗訂單的功能，請先停用或確認現有 LIS 工作流程；本程式目前只確認收到查詢訊息，沒有訂單資料可供回覆。

## 輸出檔案

結果存於 `04_資料\received`：

- `results.jsonl`：逐筆保存記錄欄位和原始記錄。
- `reports.txt`：方便檢視的檢體結果摘要。
- `raw-traffic.log`：Ethernet 原始傳輸位元組與方向。

資料可能包含病患／檢體資訊，請勿公開分享。程式用於接收與檢視儀器傳輸內容，不取代檢驗結果覆核。

## 規格與限制

Ethernet 實作依 `../00.Interface/Exhibit9 AX-4060-C-49A-219_Ethernet Communication Specifications_RevB.pdf`。提供的 Ethernet 規格限定 AX-4030 標準格式。AX-4280 相容格式是 RS-232C 用格式，不能用於 Ethernet；這個版本不實作 RS-232C。此工作區沒有連接中的 AX-4060/XPORT，因此尚未以實機確認 IP 設定、訂單查詢流程和回覆行為。

