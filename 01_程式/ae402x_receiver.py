#!/usr/bin/env python3
"""Receive AE-402x standard-format results over Ethernet or RS-232C.

The application only ingests device data. Protocol ACK/NAK replies are still
sent because the instrument requires them for reliable transport.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import socket
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ACK = b"\x06"
NAK = b"\x15"
EOT = b"\x04"
SOH = b"\x01"
STX = b"\x02"
ENQ = b"\x05"
SERIAL_EOT = b"\x14"

ETHERNET_BOUNDARY = re.compile(rb"[\x01\x04\r]")
SERIAL_FRAME_BOUNDARY = re.compile(rb"[\x02\x05\x14]|\r\n")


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
        # Preserve optional patient fields. The published AE-402x example only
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


def _first(records: list[dict[str, Any]], record_type: str) -> dict[str, Any]:
    return next((record for record in records if record.get("type") == record_type), {})


def _format_components(value: str) -> str:
    return " / ".join(part.strip() for part in value.split("^") if part.strip()) or "-"


def format_report(message: dict[str, Any]) -> str:
    records = message["records"]
    header = _first(records, "H")
    order = _first(records, "O")
    patient = _first(records, "P")
    results = [record for record in records if record.get("type") == "R"]
    sample_id = order.get("sample_id", "")
    if not sample_id or set(sample_id) == {"-"}:
        sample_id = "未提供"
    raw_name = patient.get("patient_name", "")
    name = " ".join(part.strip() for part in raw_name.split("^") if part.strip()) or "未由儀器傳輸"

    lines = [
        "=" * 72,
        "AE-402x 檢驗報告",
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
            value = _format_components(result.get("value", ""))
            unit = _format_components(result.get("unit", ""))
            flag = result.get("flag", "").strip()
            flag_text = {"*": "異常", "!": "顏色異常"}.get(flag, "")
            detail = f"  [{flag_text}]" if flag_text else ""
            lines.append(f"  {item:<12} {value} {unit}{detail}".rstrip())
    else:
        lines.append("  （沒有測量結果記錄）")
    lines.append("=" * 72)
    return "\n".join(lines)


class MessageWriter:
    def __init__(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        self.path = output_dir / "results.jsonl"
        self.report_path = output_dir / "reports.txt"
        self.records: list[dict[str, Any]] = []
        self.pending_text_offset: int | None = None

    def _save_message(self, message: dict[str, Any]) -> None:
        line = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        with self.path.open("ab") as stream:
            offset = stream.tell()
            stream.write(line)
        if self.pending_text_offset is None:
            self.pending_text_offset = offset
        logging.info("Saved complete message to %s", self.path)

    def flush_text_reports(self) -> None:
        if self.pending_text_offset is None:
            return
        try:
            with self.path.open("rb") as source:
                source.seek(self.pending_text_offset)
                while line := source.readline():
                    report_text = format_report(json.loads(line))
                    with self.report_path.open("a", encoding="utf-8") as stream:
                        stream.write(report_text + "\n\n")
                    self.pending_text_offset = source.tell()
                    try:
                        print("\n" + report_text, flush=True)
                    except OSError as exc:
                        logging.warning("Could not display the saved report on stdout: %s", exc)
            self.pending_text_offset = None
        except (OSError, ValueError) as exc:
            logging.warning("Could not update %s: %s. The result is saved in %s.",
                            self.report_path, exc, self.path)

    def discard_incomplete(self) -> None:
        if self.records:
            logging.warning("Discarding incomplete message (%d records).", len(self.records))
            self.records.clear()

    def add(self, record_bytes: bytes) -> bool:
        if not record_bytes:
            return False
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
            return True
        return False


def log_raw(output_dir: Path, transport: str, data: bytes) -> None:
    with (output_dir / "raw-traffic.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{now_iso()} {transport} RX {data.hex(' ')}\n")


def receive_ethernet(args: argparse.Namespace, writer: MessageWriter,
                     stop_event: Any | None = None) -> None:
    logging.info("Connecting to instrument %s:%d", args.host, args.port)
    with socket.create_connection((args.host, args.port), timeout=args.timeout) as sock:
        sock.settimeout(1.0)
        logging.info("Connected. Waiting for AE-402x data; press Ctrl+C to stop.")
        buffer = bytearray()
        in_message = False
        while True:
            if stop_event is not None and stop_event.is_set():
                writer.discard_incomplete()
                logging.info("Stopped by user.")
                return
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                writer.discard_incomplete()
                logging.warning("Instrument closed the TCP connection.")
                return
            log_raw(args.output_dir, "ETH", chunk)
            buffer.extend(chunk)

            while buffer:
                if not in_message:
                    start = buffer.find(SOH)
                    if start < 0:
                        # Ignore protocol response bytes outside a message.
                        buffer.clear()
                        break
                    del buffer[:start + 1]
                    writer.discard_incomplete()
                    in_message = True

                boundary = ETHERNET_BOUNDARY.search(buffer)
                if boundary is None:
                    break
                record = bytes(buffer[:boundary.start()])
                marker = boundary[0]
                del buffer[:boundary.end()]
                if marker == SOH:
                    writer.discard_incomplete()
                elif marker == EOT:
                    writer.discard_incomplete()
                    sock.sendall(ACK + EOT)
                    in_message = False
                    logging.info("Message ended; sent ACK+EOT.")
                elif record:
                    completed = writer.add(record)
                    sock.sendall(ACK)
                    if completed:
                        writer.flush_text_reports()


def checksum_ok(frame: bytes) -> bool:
    # STX FN DATA ETB/ETX CSH CSL CR LF
    if len(frame) < 8 or frame[0] != STX[0] or frame[-2:] != b"\r\n":
        return False
    terminator = frame[-5]
    if terminator not in (0x17, 0x03):
        return False
    expected = sum(frame[1:-4]) % 256
    try:
        actual = int(frame[-4:-2].decode("ascii"), 16)
    except (UnicodeDecodeError, ValueError):
        return False
    return actual == expected


def receive_serial(args: argparse.Namespace, writer: MessageWriter,
                   stop_event: Any | None = None) -> None:
    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("RS-232C support requires pyserial. Install it with: python -m pip install pyserial") from exc

    logging.info("Opening %s at %d bps (8N1)", args.serial_port, args.baudrate)
    with serial.Serial(args.serial_port, args.baudrate, timeout=1,
                       bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                       stopbits=serial.STOPBITS_ONE) as port:
        logging.info("Connected. Waiting for AE-402x data; press Ctrl+C to stop.")
        buffer = bytearray()
        record_buffer = bytearray()
        last_frame = None
        while True:
            if stop_event is not None and stop_event.is_set():
                writer.discard_incomplete()
                logging.info("Stopped by user.")
                return
            chunk = port.read(4096)
            if not chunk:
                continue
            log_raw(args.output_dir, "SERIAL", chunk)
            buffer.extend(chunk)

            while buffer:
                control = buffer[0]
                if control in (ENQ[0], SERIAL_EOT[0]):
                    del buffer[0]
                    writer.discard_incomplete()
                    record_buffer.clear()
                    last_frame = None
                    port.write(ACK)
                    if control == SERIAL_EOT[0]:
                        logging.info("Message ended; sent ACK.")
                    continue
                if control != STX[0]:
                    del buffer[0]
                    continue

                boundary = SERIAL_FRAME_BOUNDARY.search(buffer, 1)
                if boundary is None:
                    break
                if boundary[0] != b"\r\n":
                    # Resume at the next control byte after a truncated frame.
                    del buffer[:boundary.start()]
                    continue
                frame = bytes(buffer[:boundary.end()])
                del buffer[:boundary.end()]
                if not checksum_ok(frame):
                    logging.warning("Bad RS-232C frame/checksum; sent NAK.")
                    port.write(NAK)
                    continue
                if frame == last_frame:
                    # A retransmitted frame still needs an ACK.
                    port.write(ACK)
                    continue
                last_frame = frame

                data = frame[2:-5]
                record_buffer.extend(data)
                completed = False
                while True:
                    try:
                        record_end = record_buffer.index(0x0D)
                    except ValueError:
                        break
                    completed = writer.add(bytes(record_buffer[:record_end])) or completed
                    del record_buffer[:record_end + 1]
                port.write(ACK)
                if completed:
                    writer.flush_text_reports()


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Receive AE-402x standard-format results and save complete messages as JSONL."
    )
    parser.add_argument("--transport", choices=("ethernet", "serial"), required=True,
                        help="Instrument connection type")
    parser.add_argument("--host", help="Instrument IP address for Ethernet")
    parser.add_argument("--port", type=int, default=28000, help="TCP port (default: 28000)")
    parser.add_argument("--serial-port", help="Serial port, e.g. COM3")
    parser.add_argument("--baudrate", type=int, default=9600, help="Serial baud rate (default: 9600)")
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
    if args.transport == "serial" and not args.serial_port:
        parser.error("--serial-port is required for RS-232C")

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    writer = MessageWriter(args.output_dir)
    try:
        if args.transport == "ethernet":
            receive_ethernet(args, writer)
        else:
            receive_serial(args, writer)
    except KeyboardInterrupt:
        logging.info("Stopped by user.")
    except (OSError, RuntimeError) as exc:
        logging.error("Receiver stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

