"""One slow or busy image host must not hold up a run."""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from imagesourcing.phase1 import process, search


class Host(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/trickle.jpg":
            self.send_response(200)
            self.send_header("Content-Length", "500000")
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    time.sleep(0.1)
            except OSError:
                pass
            return
        self.send_response(429)
        self.send_header("Retry-After", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def host():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Host)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def fails_within(url, seconds):
    started = time.monotonic()
    with pytest.raises(process.ProcessError):
        process.download_image(search.Candidate(url, "x", 1, 1, "", ""))
    assert time.monotonic() - started < seconds


def test_a_long_retry_after_is_not_obeyed(host):
    fails_within(f"{host}/busy.jpg", 20)


def test_a_trickling_download_meets_the_deadline(host, monkeypatch):
    monkeypatch.setattr(process, "DOWNLOAD_DEADLINE_SECONDS", 1)
    fails_within(f"{host}/trickle.jpg", 4)
