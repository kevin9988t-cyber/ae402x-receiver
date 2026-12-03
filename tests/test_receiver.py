import argparse
import json
import runpy
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch


SOURCE_DIR = next(Path(__file__).resolve().parents[1].glob("*/ae402x_receiver.py")).parent
sys.path.insert(0, str(SOURCE_DIR))
import ae402x_receiver as receiver

ReceiverApp = runpy.run_path(str(SOURCE_DIR / "ae402x_receiver_gui.pyw"))["ReceiverApp"]


def records(sample_id, value):
    return f"H|SYNTHETIC\rO|1|{sample_id}\rR|1|SYNTHETIC|{value}\rL|1|N\r".encode("ascii")


def serial_frame(number, data, end=b"\x17"):
    body = str(number).encode() + data + end
    return b"\x02" + body + f"{sum(body) % 256:02X}".encode() + b"\r\n"


class ReceiverTest(unittest.TestCase):
    def setUp(self):
        temp_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temp_directory.cleanup)
        self.output_dir = Path(temp_directory.name)
        printer = patch("builtins.print")
        printer.start()
        self.addCleanup(printer.stop)

    def assert_reports(self, writer, expected):
        messages = [json.loads(line) for line in writer.path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(messages), len(expected))
        for message, (sample_id, value) in zip(messages, expected):
            orders = [record["sample_id"] for record in message["records"] if record["type"] == "O"]
            results = [record["value"] for record in message["records"] if record["type"] == "R"]
            self.assertEqual(orders, [sample_id])
            self.assertEqual(results, [value])
        self.assertEqual(writer.records, [])

    def test_ethernet_recovers_at_end_or_new_start_with_partial_record(self):
        for recovery in (b"", b"\x04"):
            with self.subTest(recovery=recovery):
                writer = receiver.MessageWriter(self.output_dir / str(len(recovery)))
                sock = MagicMock()
                sock.__enter__.return_value = sock
                sock.recv.side_effect = [
                    b"noise\x01H|SYNTHETIC\rO|1|ABORTED\rR|1|",
                    b"INCOMPLETE" + recovery + b"\x01",
                    records("RECEIVED-B", "VALUE-B")[:12],
                    records("RECEIVED-B", "VALUE-B")[12:] + b"\x04\x01"
                    + records("RECEIVED-C", "VALUE-C") + b"\x04",
                    b"",
                ]
                args = argparse.Namespace(host="example.invalid", port=28000, timeout=15, output_dir=writer.path.parent)
                with patch.object(receiver.socket, "create_connection", return_value=sock), self.assertLogs(level="WARNING"):
                    receiver.receive_ethernet(args, writer)

                self.assert_reports(writer, [("RECEIVED-B", "VALUE-B"), ("RECEIVED-C", "VALUE-C")])
                replies = [call(b"\x06")] * 2
                if recovery:
                    replies.append(call(b"\x06\x04"))
                replies.extend(([call(b"\x06")] * 4 + [call(b"\x06\x04")]) * 2)
                self.assertEqual(sock.sendall.call_args_list, replies)

    def test_ethernet_acks_saved_result_even_when_text_report_is_blocked(self):
        writer = receiver.MessageWriter(self.output_dir)
        writer.report_path.mkdir()
        args = argparse.Namespace(host="example.invalid", port=28000, timeout=15, output_dir=self.output_dir)

        def receive_one(sample_id, value):
            sock = MagicMock()
            sock.__enter__.return_value = sock
            sock.recv.side_effect = [receiver.SOH + records(sample_id, value) + receiver.EOT, b""]
            with patch.object(receiver.socket, "create_connection", return_value=sock):
                receiver.receive_ethernet(args, writer)
            self.assertEqual(sock.sendall.call_args_list,
                             [call(receiver.ACK)] * 4 + [call(receiver.ACK + receiver.EOT)])

        with self.assertLogs(level="WARNING") as logs:
            receive_one("SAVED-A", "VALUE-A")
        self.assertTrue(any("Could not update" in line for line in logs.output))
        self.assert_reports(writer, [("SAVED-A", "VALUE-A")])
        writer.report_path.rmdir()

        with self.assertLogs(level="WARNING"):
            receive_one("SAVED-B", "VALUE-B")
        self.assert_reports(writer, [("SAVED-A", "VALUE-A"), ("SAVED-B", "VALUE-B")])
        text = writer.report_path.read_text(encoding="utf-8")
        self.assertEqual(text.count("SAVED-A"), 1)
        self.assertEqual(text.count("SAVED-B"), 1)

    def test_serial_does_not_ack_result_when_jsonl_cannot_be_written(self):
        writer = receiver.MessageWriter(self.output_dir)
        writer.path.mkdir()
        port = MagicMock()
        port.__enter__.return_value = port
        port.read.side_effect = [receiver.ENQ + serial_frame(1, records("UNSAVED", "VALUE-A"), b"\x03")]
        serial = SimpleNamespace(Serial=MagicMock(return_value=port), EIGHTBITS=8, PARITY_NONE="N", STOPBITS_ONE=1)
        args = argparse.Namespace(serial_port="COM-DEMO", baudrate=9600, output_dir=self.output_dir)

        with patch.dict(sys.modules, {"serial": serial}), self.assertRaises(OSError):
            receiver.receive_serial(args, writer)

        self.assertEqual(port.write.call_args_list, [call(receiver.ACK)])

    def test_serial_recovers_after_partial_record_and_frame(self):
        for recovery in (b"", b"\x14"):
            with self.subTest(recovery=recovery):
                writer = receiver.MessageWriter(self.output_dir / str(len(recovery)))
                stop = threading.Event()
                port = MagicMock()
                port.__enter__.return_value = port
                serial = SimpleNamespace(Serial=MagicMock(return_value=port), EIGHTBITS=8, PARITY_NONE="N", STOPBITS_ONE=1)
                report_b = records("RECEIVED-B", "VALUE-B")
                frame_b = serial_frame(2, report_b[18:], b"\x03")
                corrupt_b = frame_b[:-4] + b"ZZ\r\n"
                report_c = records("RECEIVED-C", "VALUE-C")
                chunks = iter([
                    b"\x05" + serial_frame(1, b"H|SYNTHETIC\rO|1|ABORTED\rR|1|STALE")
                    + b"\x022TRUNCATED",
                    b"FRAME" + recovery + b"\x05" + serial_frame(1, report_b[:18])
                    + frame_b[:10] + corrupt_b[:8],
                    corrupt_b[8:] + frame_b + frame_b + b"\x14\x05"
                    + serial_frame(1, report_c, b"\x03") + b"\x14",
                ])

                def read(_size):
                    chunk = next(chunks, b"")
                    if not chunk:
                        stop.set()
                    return chunk

                port.read.side_effect = read
                args = argparse.Namespace(serial_port="COM-DEMO", baudrate=9600, output_dir=writer.path.parent)
                with patch.dict(sys.modules, {"serial": serial}), self.assertLogs(level="WARNING"):
                    receiver.receive_serial(args, writer, stop)

                self.assert_reports(writer, [("RECEIVED-B", "VALUE-B"), ("RECEIVED-C", "VALUE-C")])
                replies = [call(b"\x06")] * (2 + bool(recovery))
                replies.extend([call(b"\x06"), call(b"\x06"), call(b"\x15")] + [call(b"\x06")] * 6)
                self.assertEqual(port.write.call_args_list, replies)

    def test_report_refresh_preserves_selected_occurrence_after_append(self):
        writer = receiver.MessageWriter(self.output_dir)
        for value in ("FIRST", "SELECTED"):
            for record in records("SAME-SAMPLE", value).split(b"\r"):
                writer.add(record)

        app = ReceiverApp.__new__(ReceiverApp)
        app.output_dir = SimpleNamespace(get=lambda: str(self.output_dir))
        app._report_signature = None
        app.report_rows = {}
        app.report_count = MagicMock()
        app._set_report_text = MagicMock()
        app.report_list = MagicMock()
        rows = []

        def insert(_parent, _position, *, iid, **_kwargs):
            self.assertNotIn(iid, rows)
            rows.append(iid)
            return iid

        def delete(*_ids):
            rows.clear()
            app.report_list.selection.return_value = ()

        def select(iid):
            app.report_list.selection.return_value = (iid,)

        app.report_list.insert.side_effect = insert
        app.report_list.get_children.side_effect = lambda: tuple(rows)
        app.report_list.delete.side_effect = delete
        app.report_list.selection.return_value = ()
        app.report_list.selection_set.side_effect = select

        app._refresh_reports()
        previously_selected, = app.report_list.selection()
        with writer.path.open("a", encoding="utf-8") as stream:
            # Append an exact duplicate of the selected report and one new result.
            duplicate = writer.path.read_text(encoding="utf-8").splitlines(keepends=True)[-1]
            stream.write(duplicate)
        for record in records("SAME-SAMPLE", "NEWEST").split(b"\r"):
            writer.add(record)
        app._refresh_reports()

        self.assertEqual(app.report_list.selection(), (previously_selected,))
        self.assertEqual(rows[2], previously_selected)
        self.assertIn("SELECTED", app._set_report_text.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
