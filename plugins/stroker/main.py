"""The part of the Stroker plugin that runs inside Stash (raw interface), for the few things a page cannot do itself.

Stash starts it for one question and reads one answer from stdout. It keeps nothing, and only "keep" writes a file: a script next to its
video, and only if there is none yet. Which files belong to a scene is asked from Stash, the page names only the scene.

args: {op: ...}
  say     {m}                       a line for the log's live stream (trace, so it is in no log file): the slow way to the phone
  files   {scene}                   {files: [{name, version, axis}]}, the funscripts next to the video
  read    {scene, name}             one of them as text
  keep    {scene, text}             {path}, writes <video>.funscript
  listen  {scene, start, length}    {start, rate, low, high}: how loud the bass and the rest are, 100 times a second (base64, one byte each)
"""

import json
import sys

VIDEO = (".mp4", ".mkv", ".webm", ".avi", ".wmv", ".mov", ".m4v", ".mpg", ".mpeg", ".flv", ".ts", ".m2ts", ".divx", ".f4v", ".ogv", ".vob")
AXES = ("surge", "sway", "twist", "roll", "pitch", "vib", "vibe", "pump", "valve", "suck", "lube")
RATE = 100


class Problem(Exception):
    """Something to tell the person: in English and in German."""


def stash(conn, query, variables=None):
    import urllib.request
    c = {str(k).lower(): v for k, v in (conn or {}).items()}
    scheme, cookie, host = str(c.get("scheme") or "http").lower(), c.get("sessioncookie"), str(c.get("host") or "")
    host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else "[%s]" % host if ":" in host else host
    cookie = {str(k).lower(): v for k, v in cookie.items()}.get("value") if isinstance(cookie, dict) else cookie
    ctx = None
    if scheme == "https":
        import ssl
        ctx = ssl._create_unverified_context()          # Stash itself, on this machine
    req = urllib.request.Request("%s://%s:%d/graphql" % (scheme, host, int(c.get("port") or 9999)), json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 dict({"Content-Type": "application/json"}, **({"Cookie": "session=" + str(cookie)} if cookie else {})))
    with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
        d = json.loads(r.read())
    if d.get("errors"):
        raise ValueError(d["errors"][0].get("message"))
    return d["data"]


def videos(conn, scene):
    found = (stash(conn, "query($i: ID!) { findScene(id: $i) { files { path } } }", {"i": str(int(scene))})["findScene"] or {}).get("files")
    if not found:
        raise Problem("Stash has no video for this scene.", "Stash hat zu dieser Szene kein Video.")
    return [f["path"] for f in found]


def scripts(path):
    """The funscripts of a video: "Video.funscript", "Video.roll.funscript", "Video (hard).funscript", "Video.hard.roll.funscript"."""
    import os
    folder, stem = os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    others = [os.path.splitext(n)[0].lower() for n in names if n.lower().endswith(VIDEO) and len(os.path.splitext(n)[0]) > len(stem)]
    out = []
    for name in sorted(names, key=str.lower):
        body, end = os.path.splitext(name)
        rest = body[len(stem):]
        if end.lower() != ".funscript" or not body.lower().startswith(stem.lower()) or (rest and rest[0] not in " ._-([") or any(body.lower().startswith(o) for o in others):
            continue
        axis = rest.rsplit(".", 1)[-1].lower() if "." in rest else ""
        axis = axis if axis in AXES else ""
        out.append({"name": name, "axis": axis, "version": (rest[:-len(axis) - 1] if axis else rest).strip(" .-_")})
    return out


def op_files(conn, a):
    seen, out = set(), []
    for path in videos(conn, a["scene"]):
        for f in scripts(path):
            if f["name"] not in seen:
                seen.add(f["name"])
                out.append(f)
    return {"files": out}


def op_read(conn, a):
    import os
    for path in videos(conn, a["scene"]):
        for f in scripts(path):
            if f["name"] == a["name"]:
                full = os.path.join(os.path.dirname(path), f["name"])
                if os.path.getsize(full) > 30e6:
                    raise Problem("This script is too large.", "Dieses Skript ist zu groß.")
                with open(full, encoding="utf-8-sig", errors="replace") as fh:
                    return fh.read()
    raise Problem("This script is no longer there.", "Dieses Skript gibt es nicht mehr.")


def op_keep(conn, a):
    import os
    d = json.loads(a["text"])
    if not isinstance(d, dict) or not isinstance(d.get("actions"), list) or not d["actions"]:
        raise Problem("This is not a funscript.", "Das ist kein Funscript.")
    video = videos(conn, a["scene"])[0]
    at = os.path.splitext(video)[0] + ".funscript"
    if os.path.exists(at):
        raise Problem("There is a script next to this video already. It stays as it is.", "Neben diesem Video liegt schon ein Skript. Es bleibt, wie es ist.")
    try:
        with open(at, "x", encoding="utf-8") as fh:
            fh.write(json.dumps(d, separators=(",", ":"), ensure_ascii=False))
    except OSError:
        raise Problem("Stash may not write into the folder of this video.", "Stash darf in den Ordner dieses Videos nicht schreiben.")
    return {"path": at, "video": video}


def loud(samples):
    """How loud each hundredth of a second is, 0 to 255, against the loudest parts of this piece."""
    n = len(samples) // 80
    v = [sum(map(abs, samples[i * 80:i * 80 + 80])) for i in range(n)]
    top = sorted(v)[int(n * 0.99)] if n else 0
    k = 220.0 / max(top, 80 * 60)                       # hiss in a silent video stays hiss
    return bytes(min(255, int(x * k)) for x in v)


def op_listen(conn, a):
    import array
    import base64
    import os
    import subprocess
    start, length = max(0.0, float(a["start"])), min(900.0, max(1.0, float(a["length"])))
    path = videos(conn, a["scene"])[0]
    if not os.path.exists(path):
        raise Problem("The video file cannot be found.", "Die Videodatei ist nicht zu finden.")
    tool = (stash(conn, "{ systemStatus { ffmpegPath } }")["systemStatus"] or {}).get("ffmpegPath") or "ffmpeg"
    two = ("[0:a:0]aformat=channel_layouts=mono:sample_rates=8000,asplit[a][b];[a]lowpass=f=150,lowpass=f=150[l];[b]highpass=f=300[h];[l][h]amerge=inputs=2[o]")
    r = subprocess.run([tool, "-v", "error", "-nostdin", "-ss", "%.3f" % start, "-t", "%.3f" % length, "-i", path, "-filter_complex", two, "-map", "[o]", "-f", "s16le", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
    if not r.stdout:
        text = r.stderr.decode("utf-8", "replace")
        if "matches no streams" in text:
            raise Problem("This video has no sound.", "Dieses Video hat keinen Ton.")
        if r.returncode:
            raise Problem("ffmpeg cannot read the sound of this video.", "ffmpeg kann den Ton dieses Videos nicht lesen.")
    s = array.array("h")
    s.frombytes(r.stdout[:len(r.stdout) // 4 * 4])
    if sys.byteorder == "big":
        s.byteswap()
    return {"start": start, "rate": RATE, "low": base64.b64encode(loud(s[0::2])).decode(), "high": base64.b64encode(loud(s[1::2])).decode()}


def main():
    q = json.loads(sys.stdin.read() or "{}")
    a = q.get("args") or {}
    if a.get("op") == "say":
        sys.stderr.write("\x01t\x02" + "".join(c for c in str(a["m"]) if c.isalnum() or c in ":-_") + "\n")
        return "said"
    return {"files": op_files, "read": op_read, "keep": op_keep, "listen": op_listen}[a["op"]](q.get("server_connection"), a)


if __name__ == "__main__":
    try:
        out = {"output": main()}
    except Problem as exc:
        out = {"output": {"problem": list(exc.args)}}
    except Exception as exc:  # noqa: BLE001
        out = {"error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(out))
