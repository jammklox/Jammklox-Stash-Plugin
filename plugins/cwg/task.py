"""Runs inside Stash (raw interface): puts a finished picture of CWG into a folder of the library.

The CWG service calls this after a click on "Add to Stash", because it may write into its own folder only, while Stash may write to
the library. The picture comes in parts. The folder has to be inside one of Stash's own library folders (asked from Stash, not taken
from the caller), the name has to be one of CWG's, the content has to be a picture, and a file that exists is never replaced.

args: {mode: "write", folder, name, part, parts, size, data: base64}
output: {path} with the last part, {ok: true} before that

It can also pass a question on to a language model that answers only on this machine or inside Stash's container (writer.py). Only
addresses of the own network are possible, and only the few paths such a server has.

args: {mode: "ask", url, body: JSON as text, or "" for a GET}
output: {status, text}
"""

import base64
import http.client
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.request
from urllib.parse import urlsplit

NAME = re.compile(r"cwg-\d{1,9}(-[a-z0-9-]{1,80})?\.(png|jpg|webp)")
MOST = 200_000_000
ASK = ("/api/tags", "/api/chat", "/v1/models", "/v1/chat/completions")


def libraries(conn):
    """Stash's library folders in which it looks for pictures."""
    c = {str(k).lower(): v for k, v in (conn or {}).items()}
    scheme, cookie, host = str(c.get("scheme") or "http").lower(), c.get("sessioncookie"), str(c.get("host") or "")
    host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else "[%s]" % host if ":" in host else host
    cookie = {str(k).lower(): v for k, v in cookie.items()}.get("value") if isinstance(cookie, dict) else cookie
    ctx = None
    if scheme == "https":
        import ssl
        ctx = ssl._create_unverified_context()          # Stash itself, on this machine
    req = urllib.request.Request("%s://%s:%d/graphql" % (scheme, host, int(c.get("port") or 9999)), json.dumps({"query": "{ configuration { general { stashes { path excludeImage } } } }"}).encode(),
                                 dict({"Content-Type": "application/json"}, **({"Cookie": "session=" + str(cookie)} if cookie else {})))
    with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
        d = json.loads(r.read())
    if d.get("errors"):
        raise ValueError(d["errors"][0].get("message"))
    return [s["path"] for s in d["data"]["configuration"]["general"]["stashes"] if not s["excludeImage"]]


def inside(folder, roots):
    """Is this folder one of the roots or below one? Links are followed first."""
    f = os.path.realpath(folder)
    return any(os.path.commonpath([f, r]) == r for r in map(os.path.realpath, roots))


def is_picture(path):
    with open(path, "rb") as fh:
        b = fh.read(12)
    return b[:8] == b"\x89PNG\r\n\x1a\n" or b[:3] == b"\xff\xd8\xff" or b[:4] == b"RIFF" and b[8:12] == b"WEBP"


def write(a, roots):
    folder, name, k, n, size = str(a["folder"]), str(a["name"]), int(a["part"]), int(a["parts"]), int(a["size"])
    if not NAME.fullmatch(name):
        raise ValueError("this is no name of a CWG picture")
    if not os.path.isabs(folder) or not inside(folder, roots):
        raise ValueError("the folder is not inside one of Stash's libraries: " + folder)
    if not 0 <= k < n or not 0 < size <= MOST:
        raise ValueError("wrong size")
    data, part = base64.b64decode(a["data"], validate=True), os.path.join(folder, "." + name + ".part")
    if k == 0:
        os.makedirs(folder, exist_ok=True)
    try:
        with open(part, "wb" if k == 0 else "ab") as fh:
            fh.write(data)
        if k < n - 1:
            return {"ok": True}
        if os.path.getsize(part) != size or not is_picture(part):
            raise ValueError("the picture arrived damaged")
        base, ext = os.path.splitext(name)
        for i in range(1, 1000):                         # never over a file that is already there
            path = os.path.join(folder, name if i == 1 else "%s-%d%s" % (base, i, ext))
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o664))
            except FileExistsError:
                continue
            try:
                os.replace(part, path)
            except OSError:
                os.remove(path)                          # only the empty file from a moment ago
                raise
            return {"path": path}
        raise ValueError("too many files with this name")
    except Exception:
        if os.path.exists(part):
            os.remove(part)
        raise


def home(host, port):
    """The address behind a name, if it is in the own network."""
    at = [x[4][0] for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    for a in at:
        ip = ipaddress.ip_address(a.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if ip.is_global or ip.is_multicast or ip.is_unspecified:
            raise ValueError("%s is not in your own network" % host)
    return at[0]


def ask(a):
    u = urlsplit(str(a["url"]))
    if u.scheme != "http" or u.path not in ASK or u.query or u.username or not u.hostname:
        raise ValueError("this is no address of a language model")
    body, port = str(a.get("body") or "").encode(), u.port or 80
    try:
        c = http.client.HTTPConnection(home(u.hostname, port), port, timeout=900)          # the address that was checked, not the name again
        c.request("POST" if body else "GET", u.path, body or None, {"Host": u.netloc, "Content-Type": "application/json"})
        r = c.getresponse()
        return {"status": r.status, "text": r.read(4_000_000).decode("utf-8", "replace")}
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("the language model does not answer: %s" % exc) from exc


def main():
    q = json.loads(sys.stdin.read() or "{}")
    a = q.get("args") or {}
    if a.get("mode") == "ask":
        return ask(a)
    if a.get("mode") != "write":
        raise ValueError("unknown mode")
    return write(a, libraries(q.get("server_connection")))


if __name__ == "__main__":
    try:
        out = {"output": main()}
    except PermissionError as exc:
        out = {"error": "Stash may not write there: %s" % (exc.filename or exc)}
    except Exception as exc:  # noqa: BLE001
        out = {"error": "%s" % exc if isinstance(exc, ValueError) else "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(out))
