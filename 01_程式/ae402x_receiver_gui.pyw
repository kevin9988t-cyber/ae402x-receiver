"""Windows desktop interface for the AE-402x receiver."""
from __future__ import annotations

import logging
import queue
import socket
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from types import SimpleNamespace

import ae402x_receiver as receiver


class QueueHandler(logging.Handler):
    def __init__(self, events: queue.Queue[str]) -> None:
        super().__init__()
        self.events = events

    def emit(self, record: logging.LogRecord) -> None:
        self.events.put(self.format(record))


class ReceiverApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("AE-4020")
        root.geometry("1080x740")
        root.minsize(820, 600)
        root.configure(bg="#f4f7fb")
        self.events: queue.Queue[str] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.transport = tk.StringVar(value="ethernet")
        self.host = tk.StringVar()
        self.port = tk.StringVar(value="28000")
        self.serial_port = tk.StringVar(value="COM3")
        self.baudrate = tk.StringVar(value="9600")
        app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        project_dir = app_dir.parent
        self.output_dir = tk.StringVar(value=str(project_dir / "04_資料" / "received"))
        self.settings_configured = False
        self.status = tk.StringVar(value="尚未連線")
        self.report_rows: dict[str, str] = {}
        self._report_signature: tuple[str, int, int] | None = None
        self._next_report_refresh = 0.0
        self._style()
        self._build()
        handler = QueueHandler(self.events)
        handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)s  %(message)s", "%H:%M:%S"))
        logging.getLogger().handlers = [handler]
        logging.getLogger().setLevel(logging.INFO)
        self.root.after(150, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _style(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#f4f7fb")
        style.configure("Card.TFrame", background="white")
        style.configure("TLabel", background="white", foreground="#26354a", font=("Microsoft JhengHei UI", 10))
        style.configure("Status.TLabel", background="white", foreground="#53647a", font=("Microsoft JhengHei UI", 10, "bold"))
        style.configure("Count.TLabel", background="white", foreground="#53647a", font=("Microsoft JhengHei UI", 10))
        style.configure("Title.TLabel", background="#f4f7fb", foreground="#172b4d", font=("Microsoft JhengHei UI", 16, "bold"))
        style.configure("TButton", font=("Microsoft JhengHei UI", 10), padding=(12, 8), borderwidth=0)
        style.configure("Accent.TButton", background="#176b54", foreground="white")
        style.map("Accent.TButton", background=[("active", "#10553f"), ("disabled", "#b8c8c1")])
        style.configure("Treeview", background="white", fieldbackground="white", foreground="#26354a", font=("Microsoft JhengHei UI", 10), rowheight=34, borderwidth=0)
        style.map("Treeview", background=[("selected", "#dceee8")], foreground=[("selected", "#173c32")])
        style.configure("Treeview.Heading", background="#edf2f7", foreground="#42536a", font=("Microsoft JhengHei UI", 10, "bold"), padding=(10, 11), relief="flat")
        style.map("Treeview.Heading", background=[("active", "#e3eaf2")])
        style.configure("TNotebook", background="#f4f7fb", borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background="#e9eef4", foreground="#53647a", font=("Microsoft JhengHei UI", 10, "bold"), padding=(16, 10))
        style.map("TNotebook.Tab", background=[("selected", "white")], foreground=[("selected", "#176b54")])

    def _build(self) -> None:
        outer = ttk.Frame(self.root, padding=(22, 18)); outer.pack(fill="both", expand=True)
        toolbar = ttk.Frame(outer); toolbar.pack(fill="x", pady=(0, 14))
        self.settings_button = ttk.Button(toolbar, text="連線設定", command=self._open_settings)
        self.settings_button.pack(side="right", padx=(8, 0))
        self.start_button = ttk.Button(toolbar, text="開始接收", style="Accent.TButton", command=self._start)
        self.start_button.pack(side="right", padx=(8, 0))
        self.stop_button = ttk.Button(toolbar, text="停止", command=self._stop, state="disabled")
        self.stop_button.pack(side="right")

        status_card = ttk.Frame(outer, style="Card.TFrame", padding=(16, 13)); status_card.pack(fill="x", pady=(0, 14))
        ttk.Label(status_card, text="連線狀態", style="Status.TLabel").pack(side="left")
        ttk.Label(status_card, textvariable=self.status, style="Status.TLabel").pack(side="left", padx=(12, 0))

        notebook = ttk.Notebook(outer); notebook.pack(fill="both", expand=True)
        report_page = ttk.Frame(notebook, style="TFrame", padding=14)
        log_page = ttk.Frame(notebook, style="TFrame", padding=14)
        notebook.add(report_page, text="檢體報告"); notebook.add(log_page, text="連線紀錄")

        report_page.columnconfigure(0, weight=1); report_page.rowconfigure(1, weight=1)
        report_bar = ttk.Frame(report_page, style="Card.TFrame", padding=(4, 2, 4, 12)); report_bar.grid(row=0, column=0, sticky="ew")
        self.report_count = tk.StringVar(value="尚無檢體報告")
        ttk.Label(report_bar, textvariable=self.report_count, style="Count.TLabel").pack(side="left")
        report_body = ttk.Frame(report_page, style="Card.TFrame", padding=1)
        report_body.grid(row=1, column=0, sticky="nsew")
        report_body.columnconfigure(0, weight=1); report_body.rowconfigure(1, weight=3); report_body.rowconfigure(4, weight=1)
        ttk.Label(report_body, text="每列一個檢體｜尿液項目固定為欄位", font=("Microsoft JhengHei UI", 10, "bold")).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 8))
        table_frame = ttk.Frame(report_body, style="Card.TFrame")
        table_frame.grid(row=1, column=0, sticky="nsew", padx=(10, 8))
        table_frame.rowconfigure(0, weight=1); table_frame.columnconfigure(0, weight=1)
        columns = ("sample", "received", "GLU", "BIL", "KET", "SG", "BLD", "pH", "PRO", "URO", "NIT", "LEU", "other")
        headings = {"sample": "檢體條碼號", "received": "接收時間", "GLU": "GLU", "BIL": "BIL", "KET": "KET", "SG": "SG", "BLD": "BLD", "pH": "pH", "PRO": "PRO", "URO": "URO", "NIT": "NIT", "LEU": "LEU", "other": "其他項目"}
        widths = {"sample": 145, "received": 145, "GLU": 86, "BIL": 86, "KET": 86, "SG": 76, "BLD": 86, "pH": 68, "PRO": 86, "URO": 86, "NIT": 86, "LEU": 86, "other": 190}
        self.report_table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        for column in columns:
            self.report_table.heading(column, text=headings[column])
            self.report_table.column(column, width=widths[column], minwidth=60 if column not in ("sample", "received", "other") else 100, anchor="w")
        self.report_table.grid(row=0, column=0, sticky="nsew")
        self.report_table.tag_configure("alternate", background="#f7f9fc")
        table_y = ttk.Scrollbar(table_frame, orient="vertical", command=self.report_table.yview)
        table_y.grid(row=0, column=1, sticky="ns"); self.report_table.configure(yscrollcommand=table_y.set)
        table_x = ttk.Scrollbar(report_body, orient="horizontal", command=self.report_table.xview)
        table_x.grid(row=2, column=0, sticky="ew", padx=(10, 8), pady=(0, 7)); self.report_table.configure(xscrollcommand=table_x.set)
        ttk.Label(report_body, text="選取檢體的完整報告", font=("Microsoft JhengHei UI", 10, "bold")).grid(row=3, column=0, sticky="w", padx=12, pady=(4, 6))
        self.report_view = tk.Text(report_body, wrap="word", bg="white", fg="#26354a", relief="flat", padx=14, pady=10, font=("Microsoft JhengHei UI", 10), state="disabled", height=5)
        self.report_view.grid(row=4, column=0, sticky="nsew", padx=(10, 8), pady=(0, 10))
        report_scroll = ttk.Scrollbar(report_body, orient="vertical", command=self.report_view.yview)
        report_scroll.grid(row=4, column=1, sticky="ns", pady=(0, 10)); self.report_view.configure(yscrollcommand=report_scroll.set)
        self.report_table.bind("<<TreeviewSelect>>", self._show_selected_report)
        log_page.columnconfigure(0, weight=1); log_page.rowconfigure(0, weight=1)
        self.log = tk.Text(log_page, height=10, wrap="word", bg="white", fg="#35445b", relief="flat", padx=14, pady=12, font=("Microsoft JhengHei UI", 10), state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_page, orient="vertical", command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky="ns"); self.log.configure(yscrollcommand=log_scroll.set)
        self._refresh_reports()

    def _open_settings(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("連線設定", "請先停止接收，再修改設定。", parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("AE-4020 連線設定")
        dialog.transient(self.root); dialog.resizable(False, False); dialog.configure(bg="#f4f7fb")
        body = ttk.Frame(dialog, padding=20); body.pack(fill="both", expand=True)
        ttk.Label(body, text="連線方式", style="Title.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        transport = tk.StringVar(value=self.transport.get())
        host = tk.StringVar(value=self.host.get()); port = tk.StringVar(value=self.port.get())
        serial_port = tk.StringVar(value=self.serial_port.get()); baudrate = tk.StringVar(value=self.baudrate.get())
        radio_row = ttk.Frame(body); radio_row.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))
        ttk.Radiobutton(radio_row, text="網路 Ethernet", variable=transport, value="ethernet", command=lambda: show_transport()).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(radio_row, text="序列埠 RS-232C", variable=transport, value="serial", command=lambda: show_transport()).pack(side="left")

        network = ttk.Frame(body, style="Card.TFrame", padding=14)
        ttk.Label(network, text="儀器 IP 位址").grid(row=0, column=0, sticky="w")
        ttk.Entry(network, textvariable=host, width=30).grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Label(network, text="TCP 埠號").grid(row=0, column=1, sticky="w", padx=(14, 0))
        ttk.Entry(network, textvariable=port, width=12).grid(row=1, column=1, sticky="w", padx=(14, 0), pady=(4, 0))
        network.columnconfigure(0, weight=1)

        serial = ttk.Frame(body, style="Card.TFrame", padding=14)
        ttk.Label(serial, text="序列埠").grid(row=0, column=0, sticky="w")
        serial_combo = ttk.Combobox(serial, textvariable=serial_port, width=18)
        serial_combo.grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Button(serial, text="重新搜尋", command=lambda: refresh_ports()).grid(row=1, column=1, padx=8)
        ttk.Label(serial, text="鮑率").grid(row=0, column=2, sticky="w", padx=(12, 0))
        ttk.Combobox(serial, textvariable=baudrate, values=("9600", "19200", "38400", "57600", "115200"), width=12, state="readonly").grid(row=1, column=2, sticky="w", padx=(12, 0), pady=(4, 0))

        def show_transport():
            network.grid_remove(); serial.grid_remove()
            (network if transport.get() == "ethernet" else serial).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 12))

        def refresh_ports():
            try:
                from serial.tools import list_ports
                ports = [item.device for item in list_ports.comports()]
                serial_combo.configure(values=ports)
                if ports and serial_port.get() not in ports:
                    serial_port.set(ports[0])
                messagebox.showinfo("序列埠", "找到：" + (", ".join(ports) if ports else "未找到序列埠。"), parent=dialog)
            except ImportError:
                messagebox.showerror("無法搜尋序列埠", "此版本缺少 RS-232C 元件。", parent=dialog)

        def save_settings():
            try:
                if transport.get() == "ethernet":
                    if not host.get().strip() or not 1 <= int(port.get()) <= 65535:
                        raise ValueError("請輸入有效的儀器 IP 位址和 TCP 埠號。")
                else:
                    if not serial_port.get().strip() or int(baudrate.get()) <= 0:
                        raise ValueError("請選擇序列埠並設定有效鮑率。")
                    try:
                        import serial  # noqa: F401
                    except ImportError:
                        raise ValueError("此版本缺少 RS-232C 元件，請重新建立應用程式。")
            except ValueError as exc:
                messagebox.showerror("設定有誤", str(exc), parent=dialog); return
            self.transport.set(transport.get()); self.host.set(host.get().strip()); self.port.set(port.get().strip())
            self.serial_port.set(serial_port.get().strip()); self.baudrate.set(baudrate.get())
            self.settings_configured = True
            dialog.destroy()

        buttons = ttk.Frame(body); buttons.grid(row=3, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="儲存設定", command=save_settings).pack(side="right")
        show_transport(); body.columnconfigure(0, weight=1)
        dialog.grab_set(); dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

    def _refresh_reports(self) -> None:
        result_file = Path(self.output_dir.get()).expanduser() / "results.jsonl"
        try:
            stat = result_file.stat()
            signature = (str(result_file.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            signature = (str(result_file), 0, 0)
        if signature == self._report_signature:
            return
        self._report_signature = signature
        selected = self.report_table.selection()[0] if self.report_table.selection() else None
        self.report_table.delete(*self.report_table.get_children())
        self.report_rows.clear()
        if not result_file.is_file():
            self.report_count.set("尚無檢體報告")
            self._set_report_text("尚無檢體報告。\n完成接收檢體資料後，報告會顯示在這裡。")
            return
        try:
            messages = []
            for line in result_file.read_text(encoding="utf-8").splitlines():
                try:
                    messages.append(receiver.json.loads(line))
                except (ValueError, TypeError):
                    continue
            formatter = receiver.MessageWriter(result_file.parent)
            for index, message in enumerate(reversed(messages)):
                records = message.get("records", [])
                order = next((record for record in records if record.get("type") == "O"), {})
                sample_id = str(order.get("sample_id", "")).strip()
                if not sample_id or set(sample_id) == {"-"}:
                    sample_id = "未提供"
                received = str(message.get("received_at", "")).replace("T", " ")[:19]
                values_by_column = {column: "" for column in ("GLU", "BIL", "KET", "SG", "BLD", "pH", "PRO", "URO", "NIT", "LEU")}
                other_items = []
                for result in records:
                    if result.get("type") != "R":
                        continue
                    raw_item = str(result.get("item", ""))
                    item_parts = [part.strip() for part in raw_item.split("^") if part.strip()]
                    item_name = item_parts[-1] if item_parts else "未知項目"
                    column = self._result_column(raw_item)
                    raw_value = str(result.get("value", ""))
                    raw_unit = str(result.get("unit", ""))
                    cell_value = formatter._format_components(raw_value) if raw_value.strip("^").strip() else ""
                    unit = formatter._format_components(raw_unit) if raw_unit.strip("^").strip() else ""
                    if unit and cell_value:
                        cell_value = f"{cell_value} {unit}".strip()
                    flag = str(result.get("flag", "")).strip()
                    if flag:
                        cell_value = f"{cell_value} [{flag}]".strip()
                    if column:
                        if values_by_column[column]:
                            values_by_column[column] += " / " + cell_value
                        else:
                            values_by_column[column] = cell_value or "—"
                    elif cell_value:
                        other_items.append(f"{item_name}: {cell_value}")
                row_values = (sample_id, received or "-", *(values_by_column[column] or "—" for column in ("GLU", "BIL", "KET", "SG", "BLD", "pH", "PRO", "URO", "NIT", "LEU")), "\n".join(other_items) or "—")
                item = self.report_table.insert("", "end", iid=f"report-{index}", values=row_values, tags=("alternate",) if index % 2 else ())
                self.report_rows[item] = formatter._format_report(message)
            self.report_count.set(f"共 {len(messages)} 筆檢體報告" if messages else "尚無檢體報告")
            if self.report_table.get_children():
                target = selected if selected in self.report_rows else self.report_table.get_children()[0]
                self.report_table.selection_set(target)
                self.report_table.focus(target)
                self._show_selected_report()
            else:
                self._set_report_text("目前沒有可檢視的完整檢體報告。")
        except (OSError, ValueError) as exc:
            self._set_report_text(f"讀取檢體報告失敗：{exc}")

    @staticmethod
    def _result_column(raw_item: str) -> str | None:
        parts = [part.strip() for part in raw_item.split("^") if part.strip()]
        code = parts[-1].upper().replace(" ", "").replace("_", "").replace("-", "") if parts else ""
        aliases = {
            "GLU": "GLU", "GLUCOSE": "GLU",
            "BIL": "BIL", "BILI": "BIL", "BILIRUBIN": "BIL",
            "KET": "KET", "KETONE": "KET", "KETONES": "KET",
            "SG": "SG", "SPGR": "SG", "SPECIFICGRAVITY": "SG",
            "BLD": "BLD", "BLOOD": "BLD", "OCCULTBLOOD": "BLD",
            "PH": "pH",
            "PRO": "PRO", "PROT": "PRO", "PROTEIN": "PRO",
            "URO": "URO", "UROB": "URO", "UROBILINOGEN": "URO",
            "NIT": "NIT", "NITRITE": "NIT",
            "LEU": "LEU", "LEUKOCYTE": "LEU", "LEUKOCYTES": "LEU", "LEUKOCYTEESTERASE": "LEU",
        }
        return aliases.get(code)

    def _set_report_text(self, content: str) -> None:
        self.report_view.configure(state="normal")
        self.report_view.delete("1.0", "end")
        self.report_view.insert("1.0", content)
        self.report_view.configure(state="disabled")

    def _show_selected_report(self, _event: object = None) -> None:
        selection = self.report_table.selection()
        if selection:
            self._set_report_text(self.report_rows.get(selection[0], ""))

    def _start(self) -> None:
        if not self.settings_configured:
            self._open_settings()
            if not self.settings_configured:
                return
        try:
            out = Path(self.output_dir.get()).expanduser()
            if self.transport.get() == "ethernet":
                host = self.host.get().strip()
                port = int(self.port.get())
                if not host or not 1 <= port <= 65535:
                    raise ValueError("請輸入有效的儀器 IP 位址和 TCP 埠號。")
                args = SimpleNamespace(transport="ethernet", host=host, port=port, timeout=15.0, output_dir=out)
            else:
                baud = int(self.baudrate.get())
                if not self.serial_port.get().strip() or baud <= 0:
                    raise ValueError("請選擇序列埠並輸入有效鮑率。")
                try:
                    import serial  # noqa: F401
                except ImportError:
                    raise ValueError("此版本缺少 RS-232C 元件，請重新安裝應用程式。")
                args = SimpleNamespace(transport="serial", serial_port=self.serial_port.get().strip(), baudrate=baud, output_dir=out)
            out.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as exc:
            messagebox.showerror("設定有誤", str(exc))
            return

        self.stop_event.clear()
        self.status.set("連線中…")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.settings_button.configure(state="disabled")
        self.worker = threading.Thread(target=self._receive, args=(args,), daemon=True)
        self.worker.start()

    def _receive(self, args: SimpleNamespace) -> None:
        writer = receiver.MessageWriter(args.output_dir)
        try:
            if args.transport == "ethernet":
                receiver.receive_ethernet(args, writer, self.stop_event)
            else:
                receiver.receive_serial(args, writer, self.stop_event)
        except (OSError, RuntimeError, socket.gaierror) as exc:
            self.events.put(f"連線錯誤：{exc}")
        finally:
            self.events.put("__STOPPED__")

    def _stop(self) -> None:
        self.stop_event.set()
        self.status.set("正在停止…")
        self.stop_button.configure(state="disabled")

    def _poll(self) -> None:
        while True:
            try:
                line = self.events.get_nowait()
            except queue.Empty:
                break
            if line == "__STOPPED__":
                self.status.set("已停止")
                self.start_button.configure(state="normal")
                self.stop_button.configure(state="disabled")
                self.settings_button.configure(state="normal")
            elif line.startswith("連線錯誤："):
                self.status.set("連線失敗")
                self._append(line)
            else:
                if "Connected." in line or "Opening " in line:
                    self.status.set("接收中" if "Connected." in line else "開啟序列埠中…")
                self._append(line)
                if "Saved complete message to" in line:
                    self._refresh_reports()
        import time
        if time.monotonic() >= self._next_report_refresh:
            self._refresh_reports()
            self._next_report_refresh = time.monotonic() + 1.5
        self.root.after(150, self._poll)

    def _append(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _close(self) -> None:
        if self.worker and self.worker.is_alive():
            self.stop_event.set()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    ReceiverApp(window)
    window.mainloop()


