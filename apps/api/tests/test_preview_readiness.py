from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

from app.previews import PreviewService, UrlPreviewHealthChecker


PAGE = b'<div id="app"></div>'


@pytest.fixture
def homepage():
    requests = []
    replies = []
    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            requests.append(self.command)
            self.send_response(200)
            self.end_headers()

        def do_GET(self):
            requests.append(self.command)
            status, mime, body, size = replies.pop(0)
            self.send_response(status)
            self.send_header("Content-Type", mime)
            if size is None:
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header("Content-Length", str(size))
            self.end_headers()
            if body is None:
                release.wait(2)
            else:
                self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests, replies
        finally:
            release.set()
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("status,mime,body,size", [
    (302, "text/html", PAGE, len(PAGE)),
    (404, "text/html", PAGE, len(PAGE)),
    (503, "text/html", PAGE, len(PAGE)),
    (200, "text/plain", PAGE, len(PAGE)),
    (200, "text/html", b"  ", 2),
    (200, "text/html", PAGE, len(PAGE) + 1),
    (200, "text/html", b"4\r\n<div\r\n", None),
    (200, "text/html", None, 10),
    (200, "text/html", b"x" * 1_048_577, 1_048_577),
], ids=["redirect", "missing", "starting", "wrong-type", "empty", "truncated", "partial-chunk", "stalled", "oversize"])
def test_unreadable_homepage_is_not_healthy(homepage, status, mime, body, size):
    url, requests, replies = homepage
    replies.append((status, mime, body, size))
    assert not UrlPreviewHealthChecker(timeout_seconds=0.2).is_healthy(url)
    assert requests == ["GET"]


def test_chunked_homepage_is_limited_even_without_declared_length(homepage, monkeypatch):
    url, requests, replies = homepage
    checker = UrlPreviewHealthChecker()
    monkeypatch.setattr(checker, "MAX_PAGE_BYTES", 4)
    replies.extend([
        (200, "text/html", b"4\r\n<br>\r\n0\r\n\r\n", None),
        (200, "text/html", b"4\r\n<br>\r\n1\r\nx\r\n0\r\n\r\n", None),
    ])
    assert checker.is_healthy(url)
    assert not checker.is_healthy(url)
    assert requests == ["GET", "GET"]


def test_invalid_preview_addresses_do_not_open_connections(monkeypatch):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr("http.client.HTTPConnection", unexpected_connection)
    checker = UrlPreviewHealthChecker()
    for url in ("http://127.0.0.1:99999", "http://example.invalid:80", "https://127.0.0.1:443"):
        assert not checker.is_healthy(url)


def test_startup_waits_for_consecutive_reads_after_warmup_stall(homepage):
    url, requests, replies = homepage
    ready = (200, "text/html; charset=utf-8", PAGE, len(PAGE))
    replies.extend([ready, (200, "text/html", None, 1), ready, ready])
    service = PreviewService(
        health_checker=UrlPreviewHealthChecker(timeout_seconds=0.2),
        health_attempts=4, health_interval_seconds=0,
    )
    assert service._wait_until_healthy(url)
    assert requests == ["GET"] * 4


def test_single_success_at_end_of_startup_budget_is_not_ready(homepage):
    url, requests, replies = homepage
    replies.extend([(404, "text/html", PAGE, len(PAGE)), (200, "text/html", PAGE, len(PAGE))])
    service = PreviewService(health_attempts=2, health_interval_seconds=0)
    assert not service._wait_until_healthy(url)
    assert requests == ["GET", "GET"]
