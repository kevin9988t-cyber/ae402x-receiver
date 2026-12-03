# AE-402x 接收器規格

## PRD｜使用範圍

- 儀器操作員在 Windows 桌面選擇 Ethernet 或 RS-232C，儲存本次執行的連線設定，開始或停止接收 AE-402x Standard Format 結果。完成的報告可在「檢體報告」查看。命令列入口提供相同的接收及存檔功能。
- 同一連線可以接續接收多筆報告。傳輸中止時，未完成資料與下一支檢體分開。新報告追加時，正在檢視的報告維持原選取。TCP 連線中斷後，桌面版需重新按「開始接收」。

## SDD｜實作行為

[接收核心](../01_%E7%A8%8B%E5%BC%8F/ae402x_receiver.py) · [桌面介面](../01_%E7%A8%8B%E5%BC%8F/ae402x_receiver_gui.pyw)

- **Ethernet**　TCP 客戶端以 `SOH` 開始組裝，收到非空的 `CR` 結尾紀錄回 `ACK`，訊息內收到 `EOT`（`0x04`）回 `ACK+EOT`。收到新的 `SOH` 或 `EOT` 時，清除先前未完成的訊息及未到 `CR` 的片段。略過訊息外的資料，直到下一個 `SOH`。停止接收或讀到 TCP 結束時也清除未完成的訊息。
- **RS-232C**　收到 `ENQ` 或 `EOT`（`0x14`）時回 `ACK`，並清除未完成的訊息、紀錄片段及上次幀。以 `STX` 開始、`CR LF` 結尾切幀，驗證 `ETB`／`ETX` 和 checksum。完整幀未通過檢查時回 `NAK`。截斷幀遇到下一個控制碼可重新同步。同一輪內，與上一個有效幀逐位元相同的幀仍回 `ACK`，並跳過重複組裝。
- **保存**　收到 `L` 紀錄時，把組裝完成的訊息追加到 `results.jsonl`。JSONL 寫入成功後回 `ACK`，再嘗試追加 `reports.txt`。文字報告寫入失敗會記錄在日誌，同一次執行期間下一筆完成接收時會重試補寫。重新開啟程式後，已保存的報告仍可從 JSONL 與桌面版檢體報告查閱。`raw-traffic.log` 另記收到的原始位元組。桌面預設放在程式所在資料夾上一層的 `04_資料/received`，命令列預設放在目前工作目錄的 `received`。
- **報告選取**　GUI 由 `results.jsonl` 讀取報告，使用與寫檔共用的 `format_report()`。同一來源檔案以原始行序號和該行的 SHA-256 摘要識別報告，讓相同檢體號或完全相同內容各有自己的列。即使新資料插入清單最前面，原選取仍能對回原列。

## TDD｜測試設計與驗收

使用含 Tkinter 的 Python，在專案根目錄執行 [接收器測試](../tests/test_receiver.py)。

```powershell
python -m unittest discover -s tests -v
```

- `test_ethernet_recovers_at_end_or_new_start_with_partial_record` 驗證未完成的訊息遇到 `EOT` 後再收到 `SOH`，或直接收到新 `SOH`，兩種情況都只保存後續兩筆完整的檢體與結果，並核對 `ACK`／`ACK+EOT` 回覆。
- `test_serial_recovers_after_partial_record_and_frame` 驗證不完整紀錄和截斷幀遇到傳輸邊界可恢復，後續兩筆報告分開保存。測試同時核對 checksum 欄位無效時的 `NAK`、重送的 `ACK` 及報告只保存一次。
- `test_report_refresh_preserves_selected_occurrence_after_append` 驗證相同檢體編號追加完全相同的一列與一筆新結果後，GUI 仍選到先前那一列，詳細內容與原選取一致。
- `test_ethernet_acks_saved_result_even_when_text_report_is_blocked` 驗證 JSONL 已寫入就回 ACK，文字報告恢復可寫後補齊兩筆。 `test_serial_does_not_ack_result_when_jsonl_cannot_be_written` 驗證主檔寫入失敗時不確認結果。

以上使用合成資料與模擬連線、介面。自動測試尚未涵蓋 TCP 在訊息中途斷線，或在仍有未完成訊息時停止接收。實機 Ethernet 與 RS-232C 通訊尚未驗證。
