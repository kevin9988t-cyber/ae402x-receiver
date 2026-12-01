# AE-402x 連線接收程式

Windows 桌面應用程式，用於接收 AE-402x Standard Format 檢驗結果。支援 Ethernet 與 RS-232C，可依檢體／條碼號檢視結果報告。

接收、保存與測試細節見 [接收器規格](docs/receiver-spec.md)。

## 建置 Windows 桌面版

需要 Windows、Python 3.10 或更新版本，以及可連線到 Python 套件來源的網路。

```powershell
& .\05_打包設定\建立桌面版.ps1
```

建置完成後，執行檔會產生在 03_應用程式。原始碼專案不含預建執行檔。

## 使用方式

開啟桌面程式，選擇「連線設定」，指定 Ethernet 或 RS-232C 並填入儀器參數，再按「開始接收」。完成的結果可在「檢體報告」頁籤依檢體／條碼號檢視。

接收資料預設儲存在專案旁的 04_資料/received，包括 results.jsonl、reports.txt 及 raw-traffic.log。這些檔案可能包含檢體或病患資訊，已由 .gitignore 排除，請勿提交或公開分享。

## 專案內容

- 01_程式：Python 接收器、桌面介面及套件設定。
- 05_打包設定：Windows 桌面版建置腳本。

程式只接收、解析並保存儀器結果。為符合通訊規格會回覆必要的 ACK；RS-232C checksum 錯誤時回覆 NAK。儀器需設定為 AE-402x Standard Format。
