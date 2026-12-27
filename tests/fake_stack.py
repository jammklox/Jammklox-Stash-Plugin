"""Fake qBittorrent, Whisparr, Prowlarr and gluetun for the Stack Hub tests (one port for all)."""

import json
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY, PASSWORD = "test-key", "test-password"
LOGINS = []
NOW = time.time()

TORRENTS = [
    {"name": "loading fast", "state": "downloading", "progress": 0.42, "dlspeed": 5000000, "eta": 600, "size": 3 * 10**9, "added_on": NOW - 60, "last_activity": NOW},
    {"name": "stuck for days", "state": "stalledDL", "progress": 0.1, "dlspeed": 0, "eta": 8640000, "size": 10**9, "added_on": NOW - 9e5, "last_activity": NOW - 3e5},
    {"name": "stalled since now", "state": "stalledDL", "progress": 0.1, "dlspeed": 0, "eta": 8640000, "size": 10**9, "added_on": NOW - 60, "last_activity": 0},
    {"name": "broken <img src=x onerror=window.xss=1>", "state": "missingFiles", "progress": 1, "size": 10**9},
    {"name": "seeding", "state": "uploading", "progress": 1, "size": 10**9},
]
JSON = {
    "/api/v3/queue": {"totalRecords": 3, "records": [
        {"title": "fine", "status": "downloading", "trackedDownloadStatus": "ok"},
        {"title": "needs help", "status": "completed", "trackedDownloadStatus": "warning", "trackedDownloadState": "importPending",
         "statusMessages": [{"title": "x", "messages": ["No files found are eligible for import"]}]}]},
    "/api/v3/health": [{"type": "warning", "message": "Update available"}, {"type": "notice", "message": "hidden"}],
    "/api/v1/indexer": [{"id": 1, "name": "One", "enable": True, "fields": [{"name": "cookie", "value": "SECRET-COOKIE"}]}, {"id": 2, "name": "Two", "enable": False}],
    "/api/v1/indexerstatus": [{"indexerId": 1, "disabledTill": "2030-01-01T00:00:00Z"}, {"indexerId": 9, "disabledTill": "2030-01-01T00:00:00Z"}],
    "/api/v1/health": [],
    "/v1/publicip/ip": {"public_ip": "192.0.2.7", "country": "Testland", "city": "Teststadt"},
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, body, headers=()):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        good = form.get("password") == [PASSWORD]
        LOGINS.append(good)
        self.answer(200, b"Ok." if good else b"Fails.", [("Set-Cookie", "SID=abc; path=/")] if good else [])

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/v2/"):
            if "SID=abc" not in (self.headers.get("Cookie") or ""):
                return self.answer(403, b"Forbidden")
            return self.answer(200, TORRENTS if path.endswith("torrents/info") else
                               {"dl_info_speed": 5000000, "up_info_speed": 1000, "connection_status": "connected"})
        if path == "/redirect/v1/publicip/ip":
            return self.answer(302, b"", [("Location", "/v1/publicip/ip")])
        if (self.headers.get("X-Api-Key") or "") != KEY:
            return self.answer(401, b"")
        self.answer(200, JSON[path]) if path in JSON else self.answer(404, b"")


def serve(port=0):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    serve(int(sys.argv[1])).serve_forever()
