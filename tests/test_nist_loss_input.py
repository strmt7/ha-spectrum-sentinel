"""Archive reads for the offline benchmark must stay bounded and exact."""

import io
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch

from benchmarks import nist_loss


class Reply:
    def __init__(self, status, headers, data=b""):
        self.status = status
        self.headers = headers
        self.data = data
        self.read_sizes = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def read(self, size):
        self.read_sizes.append(size)
        return self.data[:size]


class RangeTests(unittest.TestCase):
    def test_seek_reads_only_the_validated_range(self):
        reader = nist_loss.RangeFile("https://example.invalid/data.zip", 100)
        reader.seek(-3, 2)
        response = Reply(206, {"Content-Range": "bytes 97-99/100"}, b"abc")
        with patch.object(nist_loss, "_open_range", return_value=response) as request:
            self.assertEqual(reader.read(), b"abc")
        sent = request.call_args.args[0]
        self.assertEqual(sent.get_header("Range"), "bytes=97-99")
        self.assertEqual((reader.tell(), reader.transferred), (100, 3))

    def test_refuses_a_server_ignoring_ranges_without_reading_its_body(self):
        reader = nist_loss.RangeFile("https://example.invalid/data.zip", 100)
        response = Reply(200, {}, b"unbounded")
        with (
            patch.object(nist_loss, "_open_range", return_value=response),
            self.assertRaisesRegex(OSError, "range"),
        ):
            reader.read(2)
        self.assertEqual(response.read_sizes, [])

    def test_refuses_a_range_above_the_wire_budget_before_any_network_access(self):
        reader = nist_loss.RangeFile(
            "https://example.invalid/data.zip", nist_loss.WIRE_LIMIT + 1
        )
        with (
            patch.object(nist_loss, "_open_range") as request,
            self.assertRaisesRegex(OSError, "budget"),
        ):
            reader.read()
        request.assert_not_called()

    def test_does_not_follow_an_archive_redirect(self):
        requested = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                requested.append(self.path)
                if self.path == "/archive":
                    self.send_response(302)
                    self.send_header("Location", "/result")
                    self.send_header("Content-Length", "0")
                else:
                    self.send_response(206)
                    self.send_header("Content-Range", "bytes 0-0/100")
                    self.send_header("Content-Length", "1")
                self.end_headers()
                if self.path == "/result":
                    self.wfile.write(b"a")

        with HTTPServer(("127.0.0.1", 0), Fixture) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/archive"
                with (
                    nist_loss.RangeFile(url, 100) as reader,
                    self.assertRaisesRegex(OSError, "redirect"),
                ):
                    reader.read(1)
            finally:
                server.shutdown()
                worker.join(timeout=3)
        self.assertEqual(requested, ["/archive"])

    def test_local_archive_has_a_bounded_read_too(self):
        with io.BytesIO(b"a" * (nist_loss.WIRE_LIMIT + 1)) as file:
            with nist_loss.LocalFile(file, nist_loss.WIRE_LIMIT + 1) as reader:
                with self.assertRaisesRegex(OSError, "budget"):
                    reader.read()
                self.assertEqual(file.tell(), 0)
                reader.seek(-1, 2)
                self.assertEqual(reader.read(), b"a")
