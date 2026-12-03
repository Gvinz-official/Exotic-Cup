import http.server
import threading

from keepalive import health_url, ping


def test_health_url_normalises_trailing_slash():
    assert health_url("https://x.onrender.com/") == "https://x.onrender.com/health"
    assert health_url("https://x.onrender.com") == "https://x.onrender.com/health"
    assert health_url("") is None
    assert health_url(None) is None


def test_ping_hits_health_and_reports_status():
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert ping(f"http://127.0.0.1:{srv.server_port}/health") == 200
        assert hits == ["/health"]
    finally:
        srv.shutdown()


def test_ping_never_raises_on_dead_host():
    assert ping("http://127.0.0.1:1/health", timeout=1) is None
