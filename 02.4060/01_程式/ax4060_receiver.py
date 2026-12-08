#!/usr/bin/env python3
"""Receive AX-4060 standard-format results over Ethernet.

The application only ingests device data. Protocol ACK/NAK replies are still
sent because the instrument requires them for reliable transport.
"""

from __future__ import annotations

import argparse
import json
import logging
import socket
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ACK = b"\x06"
NAK = b"\x15"
EOT = b"\x04"
SOH = b"\x01"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_record(record: bytes) -> dict[str, Any]:
    """Decode a CR-terminated ASTM-style record, preserving empty fields."""
    text = record.decode("ascii", errors="replace")
    fields = text.split("|")
    result: dict[str, Any] = {"type": fields[0] if fields else "", "raw": text}
    kind = result["type"]
    if kind == "H":
        sender = fields[4].split("^") if len(fields) > 4 else []
        result.update({
            "device": sender[0] if sender else "",
            "serial_number": sender[1] if len(sender) > 1 else "",
            "version": sender[2].strip() if len(sender) > 2 else "",
            "communication_time": fields[13] if len(fields) > 13 else "",
        })
    elif kind == "O":
        result.update({
            "sample_id": fields[2] if len(fields) > 2 else "",
            "measurement_number": fields[3] if len(fields) > 3 else "",
            "test_strip": fields[4] if len(fields) > 4 else "",
            "priority": fields[5] if len(fields) > 5 else "",
            "sample_type": fields[15] if len(fields) > 15 else "",
            "temperature_and_error": fields[19] if len(fields) > 19 else "",
        })
    elif kind == "P":
        # Preserve optional patient fields. The published AX-4060 example only
        # sends P|1, so a name may be absent even when the analyzer has one.
        result["patient_fields"] = fields[2:]
        result["patient_name"] = fields[4].strip() if len(fields) > 4 else ""
    elif kind == "R":
        result.update({
            "sequence": fields[1] if len(fields) > 1 else "",
            "item": fields[2] if len(fields) > 2 else "",
            "value": fields[3] if len(fields) > 3 else "",
            "unit": fields[4] if len(fields) > 4 else "",
            "flag": fields[6] if len(fields) > 6 else "",
            "status": fields[8] if len(fields) > 8 else "",
            "measurement_time": fields[11] if len(fields) > 11 else "",
        })
    elif kind == "L":
        result.update({"sequence": fields[1] if len(fields) > 1 else "",
                       "end_code": fields[2] if len(fields) > 2 else ""})
    return result


class MessageWriter:
    def __init__(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        self.path = output_dir / "results.jsonl"
        self.report_path = output_dir / "reports.txt"
        self.records: list[dict[str, Any]] = []

    @staticmethod
    def _first(records: list[dict[str, Any]], record_type: str) -> dict[str, Any]:
        return next((record for record in records if record.get("type") == record_type), {})

    @staticmethod
    def _format_components(value: str) -> str:
        return " / ".join(part.strip() for part in value.split("^") if part.strip()) or "-"

    def _format_report(self, message: dict[str, Any]) -> str:
        records = message["records"]
        header = self._first(records, "H")
        order = self._first(records, "O")
        patient = self._first(records, "P")
        results = [record for record in records if record.get("type") == "R"]
        sample_id = order.get("sample_id", "")
        if not sample_id or set(sample_id) == {"-"}:
            sample_id = "未提供"
        raw_name = patient.get("patient_name", "")
        name = " ".join(part.strip() for part in raw_name.split("^") if part.strip()) or "未由儀器傳輸"

        lines = [
            "=" * 72,
            "AX-4060 檢驗報告",
            f"接收時間：{message['received_at']}",
            f"設備：{header.get('device') or '-'}  序號：{header.get('serial_number') or '-'}",
            f"檢體編號：{sample_id}",
            f"姓名：{name}",
            f"測量編號：{order.get('measurement_number') or '-'}",
            f"試紙：{order.get('test_strip') or '-'}",
            f"檢體類型：{order.get('sample_type') or '-'}",
        ]
        temperature_error = order.get("temperature_and_error", "").strip("^")
        if temperature_error:
            lines.append(f"溫度/錯誤資訊：{temperature_error}")
        lines.extend(["", "測量結果："])
        if results:
            for result in results:
                item_parts = [part.strip() for part in result.get("item", "").split("^") if part.strip()]
                item = item_parts[-1] if item_parts else "未知項目"
                value = self._format_components(result.get("value", ""))
                unit = self._format_components(result.get("unit", ""))
                flag = result.get("flag", "").strip()
                flag_text = {"*": "異常", "!": "顏色異常"}.get(flag, "")
                detail = f"  [{flag_text}]" if flag_text else ""
                lines.append(f"  {item:<12} {value} {unit}{detail}".rstrip())
        else:
            lines.append("  （沒有測量結果記錄）")
        lines.append("=" * 72)
        return "\n".join(lines)

    def _save_message(self, message: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(message, ensure_ascii=False) + "\n")
        report_text = self._format_report(message)
        print("\n" + report_text, flush=True)
        with self.report_path.open("a", encoding="utf-8") as stream:
            stream.write(report_text + "\n\n")
        logging.info("Saved complete message to %s and %s", self.path, self.report_path)

    def add(self, record_bytes: bytes) -> None:
        if not record_bytes:
            return
        parsed = parse_record(record_bytes)
        self.records.append(parsed)
        logging.info("Received %s record", parsed["type"] or "unknown")
        if parsed["type"] == "L":
            message = {
                "received_at": now_iso(),
                "records": self.records,
            }
            self._save_message(message)
            self.records = []


def log_raw(output_dir: Path, transport: str, data: bytes) -> None:
    with (output_dir / "raw-traffic.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{now_iso()} {transport} RX {data.hex(' ')}\n")


def receive_ethernet(args: argparse.Namespace, writer: MessageWriter,
                     stop_event: Any | None = None) -> None:
    """Connect to the AX-4060 XPORT server and receive SOH...EOT messages."""
    logging.info("Connecting to AX-4060 %s:%d", args.host, args.port)
    with socket.create_connection((args.host, args.port), timeout=args.timeout) as sock:
        sock.settimeout(1.0)
        logging.info("Connected. Waiting for AX-4060 data; press Ctrl+C to stop.")
        buffer = bytearray()
        in_message = False
        while True:
            if stop_event is not None and stop_event.is_set():
                logging.info("Stopped by user.")
                return
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                logging.warning("Instrument closed the TCP connection.")
                return
            log_raw(args.output_dir, "ETH", chunk)
            buffer.extend(chunk)
            while buffer:
                if not in_message:
                    try:
                        start = buffer.index(SOH[0])
                    except ValueError:
                        buffer.clear()
                        break
                    del buffer[:start + 1]
                    in_message = True
                try:
                    end = buffer.index(EOT[0])
                except ValueError:
                    if len(buffer) > 10000:
                        logging.error("Message exceeded AX-4060 maximum length; rejected.")
                        buffer.clear()
                        in_message = False
                    break
                payload = bytes(buffer[:end])
                del buffer[:end + 1]
                in_message = False
                # AX-4060 requires at least 20 ms before ACK/NAK.
                import time
                time.sleep(0.025)
                records = [part for part in payload.split(b"\r") if part]
                valid = bool(records) and all(part[:1] in (b"H", b"P", b"O", b"R", b"L", b"Q") for part in records)
                if valid:
                    for record in records:
                        writer.add(record)
                    sock.sendall(ACK + EOT)
                    logging.info("Accepted %d records; sent ACK+EOT.", len(records))
                else:
                    sock.sendall(NAK + EOT)
                    logging.warning("Rejected malformed AX-4060 message; sent NAK+EOT.")

def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Receive AX-4060 standard-format results and save complete messages as JSONL."
    )
    parser.add_argument("--transport", choices=("ethernet",), required=True,
                        help="AX-4060 Ethernet connection")
    parser.add_argument("--host", help="Instrument IP address for Ethernet")
    parser.add_argument("--port", type=int, default=28000, help="TCP port (default: 28000)")
    parser.add_argument("--timeout", type=float, default=15.0, help="TCP connect timeout in seconds")
    parser.add_argument("--output-dir", type=Path, default=Path("received"),
                        help="Folder for results.jsonl and raw-traffic.log")
    parser.add_argument("--verbose", action="store_true", help="Show debug-level logging")
    return parser


def main() -> int:
    parser = make_parser()
    args = parser.parse_args()
    if args.transport == "ethernet" and not args.host:
        parser.error("--host is required for Ethernet")

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    writer = MessageWriter(args.output_dir)
    try:
        if args.transport == "ethernet":
            receive_ethernet(args, writer)
    except KeyboardInterrupt:
        logging.info("Stopped by user.")
    except (OSError, RuntimeError) as exc:
        logging.error("Receiver stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())


