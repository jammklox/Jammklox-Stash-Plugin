"""Addresses and access data of the services.

They live in one file that only Stash's user can read (mode 600). The browser is told which
values are set, never the values. A stored key only ever goes to the address it was entered
for: changing the address drops it.
"""

import contextlib
import json
import os
from urllib.parse import urlsplit

try:
    import fcntl
except ImportError:         # Windows
    fcntl = None

SERVICES = {
    "qbittorrent": {"url": "http://localhost:8080", "secrets": ("username", "password")},
    "whisparr": {"url": "http://localhost:6969", "secrets": ("api_key",)},
    "prowlarr": {"url": "http://localhost:9696", "secrets": ("api_key",)},
    "vpn": {"url": "http://localhost:8000", "secrets": ("api_key",)},
}


def clean_url(url):
    url = str(url or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.query:
        raise ValueError("invalid address: %s" % (parts.hostname or "?"))
    return url


class Access:
    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "access.json")
        self._read()

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.data = json.load(fh)
        except (OSError, ValueError):
            self.data = {}

    def get(self, name):
        entry = self.data.get(name)
        return entry if isinstance(entry, dict) and entry.get("url") else None

    @contextlib.contextmanager
    def _changing(self):
        """Every call of the page is a process of its own: one change at a time, on fresh data."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".lock", "w") as lock:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_EX)
            self._read()
            yield
            self._write()

    def _write(self):
        tmp = self.path + ".tmp"
        if os.path.exists(tmp):
            os.unlink(tmp)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=1)
        os.replace(tmp, self.path)

    def public(self):
        """What the browser may know."""
        out = {}
        for name, spec in SERVICES.items():
            entry = self.get(name) or {}
            out[name] = {"enabled": bool(entry), "url": entry.get("url") or spec["url"],
                         "set": {key: bool(entry.get(key)) for key in spec["secrets"]}}
        return out

    def save(self, name, form):
        if name not in SERVICES:
            raise ValueError("unknown service")
        with self._changing():
            if form.get("enabled"):
                self.data[name] = self._entry(name, form, self.get(name) or {})
            else:
                self.data.pop(name, None)

    @staticmethod
    def _entry(name, form, old):
        url = clean_url(form.get("url")) or SERVICES[name]["url"]
        entry = {"url": url}
        for key in SERVICES[name]["secrets"]:
            value = str(form.get(key) or "").strip()
            if any(ord(c) < 32 for c in value):
                raise ValueError("invalid characters in %s" % key)
            if not value and old.get("url") == url:
                value = old.get(key) or ""
            if value:
                entry[key] = value
        return entry

    def mark_rejected(self, name, tried):
        """Stop logging in with a wrong password: qBittorrent bans the address after 5 tries."""
        with self._changing():
            if self.get(name) == tried:      # not if the password was changed meanwhile
                self.data[name] = dict(tried, rejected=True)
