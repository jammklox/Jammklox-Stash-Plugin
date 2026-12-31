"""Runs inside Stash (raw interface): puts a finished funscript next to its video, or takes it away again.

The Tag Review service calls this, because it may write into its own folder only, while Stash may write to the videos. Which file
belongs to a scene is asked from Stash; the caller names only the scene. A script that Tag Review has not made, or that somebody has
changed since then, is never replaced and never deleted.

args: {mode: look, save or delete, scene: id, actions: [[ms, 0 to 100], ...]}
output: {path, there: null, "ours" or "other", writable}
"""

import hashlib
import json
import os
import re
import sys
import urllib.request

HEAD = '{"version":"1.0","inverted":false,"range":100,"metadata":{"creator":"Tag Review","tags":["ai-generated"],"check":"%s"},"actions":%s}'


def text_of(actions):
    """The file: always written the same way, so that a changed one can be told from it."""
    a = json.dumps([{"at": int(t), "pos": min(100, max(0, int(p)))} for t, p in actions if int(t) >= 0], separators=(",", ":"))
    return HEAD % (hashlib.sha256(a.encode()).hexdigest()[:16], a)


def whose(path):
    """None: there is no script. "ours": exactly as we have written it. "other": anything else."""
    try:
        with open(path, encoding="utf-8") as fh:
            s = fh.read()
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "other"
    m = re.search(r'"actions":(\[.*\])\}$', s)
    return "ours" if m and s == HEAD % (hashlib.sha256(m[1].encode()).hexdigest()[:16], m[1]) else "other"


def video_of(conn, scene):
    """The path of the scene's video, from Stash."""
    c = {str(k).lower(): v for k, v in (conn or {}).items()}
    scheme, cookie, host = str(c.get("scheme") or "http").lower(), c.get("sessioncookie"), str(c.get("host") or "")
    host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else "[%s]" % host if ":" in host else host
    cookie = {str(k).lower(): v for k, v in cookie.items()}.get("value") if isinstance(cookie, dict) else cookie
    ctx = None
    if scheme == "https":
        import ssl
        ctx = ssl._create_unverified_context()          # Stash itself, on this machine
    req = urllib.request.Request("%s://%s:%d/graphql" % (scheme, host, int(c.get("port") or 9999)),
                                 json.dumps({"query": "query($i: ID!) { findScene(id: $i) { files { path } } }", "variables": {"i": str(scene)}}).encode(),
                                 dict({"Content-Type": "application/json"}, **({"Cookie": "session=" + str(cookie)} if cookie else {})))
    with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
        d = json.loads(r.read())
    if d.get("errors"):
        raise ValueError(d["errors"][0].get("message"))
    files = (d["data"]["findScene"] or {}).get("files")
    if not files:
        raise ValueError("Stash has no video for this scene")
    return files[0]["path"]


def main():
    q = json.loads(sys.stdin.read() or "{}")
    a = q.get("args") or {}
    path = video_of(q.get("server_connection"), int(a["scene"]))
    at = os.path.splitext(path)[0] + ".funscript"
    there, mode = whose(at), a.get("mode")
    if mode in ("save", "delete"):
        if there == "other":
            raise ValueError("there is a script that Tag Review has not made, it stays: " + at)
        if mode == "save":
            part = at + ".part"
            try:
                with open(part, "w", encoding="utf-8") as fh:
                    fh.write(text_of(a["actions"]))
                os.replace(part, at)
            finally:
                if os.path.exists(part):
                    os.remove(part)
        elif there:
            os.remove(at)
        there = whose(at)
    elif mode != "look":
        raise ValueError("unknown mode")
    return {"path": path, "there": there, "writable": os.access(os.path.dirname(at), os.W_OK)}


if __name__ == "__main__":
    try:
        out = {"output": main()}
    except Exception as exc:  # noqa: BLE001
        out = {"error": "%s" % exc if isinstance(exc, ValueError) else "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(out))
