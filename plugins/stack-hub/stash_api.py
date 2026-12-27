"""Small Stash GraphQL client for the raw plugin interface (stdlib only)."""

import json
import urllib.error
import urllib.request

PLUGIN_ID = "stack-hub"


def _get(mapping, key, default=None):
    if not isinstance(mapping, dict):
        return default
    for k, v in mapping.items():
        if str(k).lower() == key.lower():
            return v
    return default


class StashError(Exception):
    pass


class Stash:
    def __init__(self, server_connection):
        conn = dict(server_connection or {})
        scheme = str(_get(conn, "Scheme", "http") or "http").lower()
        host = str(_get(conn, "Host", "") or _get(conn, "Domain", "") or "localhost")
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        if ":" in host and not host.startswith("["):
            host = "[" + host + "]"
        self.url = "%s://%s:%d/graphql" % (scheme, host, int(_get(conn, "Port", 9999) or 9999))
        self.config_dir = _get(conn, "Dir", "") or ""
        self.headers = {"Content-Type": "application/json", "Accept": "application/json",
                        "User-Agent": PLUGIN_ID}
        api_key = _get(conn, "ApiKey")
        if api_key:
            self.headers["ApiKey"] = str(api_key)
        cookie = _get(conn, "SessionCookie")
        value = _get(cookie, "Value") if isinstance(cookie, dict) else cookie
        if value:
            self.headers["Cookie"] = "session=" + str(value)

    def query(self, query, variables=None, timeout=20):
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        request = urllib.request.Request(self.url, data=body, headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise StashError("Stash GraphQL HTTP %s" % exc.code)
        except urllib.error.URLError as exc:
            raise StashError("Cannot reach Stash at %s: %s" % (self.url, exc.reason))
        if result.get("errors"):
            raise StashError("; ".join(e.get("message", "?") for e in result["errors"]))
        return result.get("data") or {}

    def environment(self):
        data = self.query("""
            query StackHubEnv($ids: [ID!]) {
              configuration {
                interface { language }
                general { generatedPath databasePath stashes { path } }
                plugins(include: $ids)
              }
            }""", {"ids": [PLUGIN_ID]})
        conf = data.get("configuration") or {}
        general = conf.get("general") or {}
        paths = [s.get("path") for s in general.get("stashes") or []]
        paths += [general.get("generatedPath"), general.get("databasePath")]
        return {
            "settings": (conf.get("plugins") or {}).get(PLUGIN_ID) or {},
            "language": (conf.get("interface") or {}).get("language") or "",
            "paths": [p for p in paths if p],
        }
