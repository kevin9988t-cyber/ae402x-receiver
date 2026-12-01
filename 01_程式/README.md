# AE-402x 原始碼

此資料夾包含接收器和 Windows 桌面介面。

## Python 套件

於此資料夾執行 python -m pip install . 安裝命令列接收器。RS-232C 需額外安裝 pyserial：python -m pip install pyserial。

## Windows 桌面版

從專案根目錄執行 05_打包設定/建立桌面版.ps1。Windows 需要含 Tkinter 的 Python 3.10 或更新版本；打包腳本會安裝 PyInstaller 與 pyserial。