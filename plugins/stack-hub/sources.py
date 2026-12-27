"""Reads the state of each service. Only GET requests, apart from the qBittorrent login."""

import http.cookiejar
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from i18n import tr

TIMEOUT = 6
STALLED_AFTER = 24 * 3600


class SourceError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None     # a key must not follow a redirect to somewhere else


def _opener(*handlers):
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect, *handlers)


def fetch(url, headers=None, data=None, opener=None):
    """Returns (status, body). Messages never contain headers or form data."""
    request = urllib.request.Request(url, data=data, headers=dict(headers or {}, **{"User-Agent": "stack-hub"}))
    try:
        with (opener or _opener()).open(request, timeout=TIMEOUT) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(300)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise SourceError(tr("does not answer (%s)", "antwortet nicht (%s)") % reason)


def get_json(url, headers=None, opener=None):
    status, body = fetch(url, headers, opener=opener)
    if status in (401, 403):
        raise SourceError(tr("access denied - check the key", "Zugriff verweigert - Schlüssel prüfen"))
    if status != 200:
        raise SourceError("HTTP %s" % status)
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        raise SourceError(tr("unexpected answer - check the address", "unerwartete Antwort - Adresse prüfen"))


def _arr(cfg, path):
    return get_json(cfg["url"] + path, {"X-Api-Key": cfg.get("api_key", "")})


# ----------------------------------------------------------- qBittorrent
QBT_BROKEN = {"error": ("error", "Fehler"), "missingFiles": ("files missing", "Dateien fehlen")}
QBT_LOADING = {"downloading", "forcedDL", "metaDL", "forcedMetaDL", "stalledDL", "queuedDL", "checkingDL", "allocating"}


def qbittorrent(cfg, now=None, on_rejected=None):
    now = now or time.time()
    opener = _opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    headers = {"Referer": cfg["url"]}
    if cfg.get("username") or cfg.get("password"):
        if cfg.get("rejected"):
            raise SourceError(tr("login refused - enter the password again under Setup",
                                 "Anmeldung abgelehnt - Passwort unter „Einrichtung“ neu eingeben"))
        form = urllib.parse.urlencode({"username": cfg.get("username", ""), "password": cfg.get("password", "")})
        status, body = fetch(cfg["url"] + "/api/v2/auth/login", headers, form.encode(), opener)
        if status == 403:
            raise SourceError(tr("too many failed logins, qBittorrent blocks for a while",
                                 "zu viele Fehlversuche, qBittorrent sperrt vorübergehend"))
        if status == 401 or body.strip() == b"Fails.":
            if on_rejected:
                on_rejected()
            raise SourceError(tr("login refused - check user and password", "Anmeldung abgelehnt - Benutzer und Passwort prüfen"))
        if status not in (200, 204):
            raise SourceError("HTTP %s" % status)
    torrents = get_json(cfg["url"] + "/api/v2/torrents/info", headers, opener)
    transfer = get_json(cfg["url"] + "/api/v2/transfer/info", headers, opener)
    active, problems = [], []
    for t in torrents:
        state = t.get("state") or ""
        item = {"name": t.get("name") or "?", "progress": round(float(t.get("progress") or 0), 4),
                "speed": t.get("dlspeed") or 0, "eta": t.get("eta"), "state": state, "size": t.get("size") or 0}
        if state in QBT_BROKEN:
            problems.append(dict(item, reason=tr(*QBT_BROKEN[state])))
        elif state in ("stalledDL", "metaDL") and now - max(t.get("last_activity") or 0, t.get("added_on") or 0) > STALLED_AFTER:
            problems.append(dict(item, reason=tr("no progress for more than a day", "seit über einem Tag kein Fortschritt")))
        elif state in QBT_LOADING:
            active.append(item)
    active.sort(key=lambda i: (-i["speed"], -i["progress"]))
    return {"total": len(torrents), "downloading": len(active), "active": active[:10], "problems": problems[:20],
            "down": transfer.get("dl_info_speed") or 0, "up": transfer.get("up_info_speed") or 0,
            "connection": transfer.get("connection_status") or ""}


# -------------------------------------------------------- Whisparr, Prowlarr
def _health(cfg, version):
    return [{"level": "error" if str(h.get("type")).lower() == "error" else "warning", "text": h.get("message") or "?"}
            for h in _arr(cfg, "/api/%s/health" % version) if str(h.get("type")).lower() in ("warning", "error")]


def whisparr(cfg):
    queue = _arr(cfg, "/api/v3/queue?page=1&pageSize=100&includeUnknownMovieItems=true")
    items, stuck = queue.get("records") or [], []
    for q in items:
        status = str(q.get("trackedDownloadStatus") or "ok").lower()
        if status == "ok" and str(q.get("status")).lower() not in ("failed", "warning"):
            continue
        messages = [m for s in q.get("statusMessages") or [] for m in s.get("messages") or []]
        if q.get("errorMessage"):
            messages.insert(0, q["errorMessage"])
        stuck.append({"name": q.get("title") or "?", "reason": "; ".join(dict.fromkeys(messages))[:300]
                      or str(q.get("trackedDownloadState") or q.get("status") or "?")})
    return {"queue": queue.get("totalRecords") or len(items), "stuck": stuck[:20], "health": _health(cfg, "v3")}


def prowlarr(cfg):
    # /indexer also returns the trackers' logins: take the names only
    names = {i.get("id"): (i.get("name") or "?", bool(i.get("enable"))) for i in _arr(cfg, "/api/v1/indexer")}
    failing = [{"name": names[s["indexerId"]][0], "until": s.get("disabledTill")}
               for s in _arr(cfg, "/api/v1/indexerstatus") if s.get("disabledTill") and s.get("indexerId") in names]
    return {"indexers": len(names), "enabled": sum(1 for n in names.values() if n[1]), "failing": failing,
            "health": _health(cfg, "v1")}


def vpn(cfg):
    data = get_json(cfg["url"] + "/v1/publicip/ip", {"X-API-Key": cfg.get("api_key", "")})
    return {"ip": data.get("public_ip") or "", "country": data.get("country") or "", "city": data.get("city") or ""}


# ------------------------------------------------------------------- local
def disks(paths):
    """Free space of every file system the given paths are on."""
    seen, out = set(), []
    for path in paths:
        while path and not os.path.exists(path) and path != os.path.dirname(path):
            path = os.path.dirname(path)
        try:
            device, st = os.stat(path).st_dev, os.statvfs(path)
        except OSError:
            continue
        if device in seen or not st.f_blocks:
            continue
        seen.add(device)
        out.append({"path": path, "total": st.f_blocks * st.f_frsize, "free": st.f_bavail * st.f_frsize,
                    "used_percent": round(100.0 * (st.f_blocks - st.f_bfree) / max(1, st.f_blocks - st.f_bfree + st.f_bavail), 1)})
    return out


def host(path, now=None):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError:
        return None
    except ValueError:
        raise SourceError(tr("host.json is damaged", "host.json ist beschädigt"))
    data["age"] = max(0, int((now or time.time()) - float(data.get("time") or 0)))
    return data


READERS = {"qbittorrent": qbittorrent, "whisparr": whisparr, "prowlarr": prowlarr, "vpn": vpn}


def collect(access, paths, host_file):
    """All sources at the same time. One broken service never hides the others."""
    def run(name):
        try:
            if name == "disks":
                return {"state": "ok", "data": disks(paths)}
            if name == "host":
                data = host(host_file)
                return {"state": "ok", "data": data} if data else {"state": "off"}
            cfg = access.get(name)
            if not cfg:
                return {"state": "off"}
            extra = {"on_rejected": lambda: access.mark_rejected(name, dict(cfg))} if name == "qbittorrent" else {}
            return {"state": "ok", "data": READERS[name](cfg, **extra)}
        except SourceError as exc:
            return {"state": "error", "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - an unexpected answer must not break the page
            return {"state": "error", "error": "%s (%s)" % (tr("unexpected answer", "unerwartete Antwort"), type(exc).__name__)}
    names = list(READERS) + ["disks", "host"]
    with ThreadPoolExecutor(len(names)) as pool:
        return dict(zip(names, pool.map(run, names)))


# ---------------------------------------------------------------- problems
LABELS = {"qbittorrent": "qBittorrent", "whisparr": "Whisparr", "prowlarr": "Prowlarr", "vpn": "VPN",
          "disks": "Disk", "host": "Host"}
HOST_STALE = 3600


def problems(result):
    """The short list at the top of the page: [{level, source, text}]."""
    out = []

    def add(level, source, text):
        out.append({"level": level, "source": source, "text": text})
    for name, res in result.items():
        if res["state"] == "error":
            add("error", name, "%s: %s" % (LABELS[name], res["error"]))
    data = {n: r.get("data") or {} for n, r in result.items() if r["state"] == "ok"}
    if data.get("qbittorrent", {}).get("problems"):
        add("warning", "qbittorrent", tr("%d download(s) stuck", "%d Download(s) hängen") % len(data["qbittorrent"]["problems"]))
    if data.get("qbittorrent", {}).get("connection") == "disconnected":
        add("error", "qbittorrent", tr("qBittorrent has no connection", "qBittorrent hat keine Verbindung"))
    if data.get("whisparr", {}).get("stuck"):
        add("warning", "whisparr", tr("%d import(s) need attention", "%d Import(e) brauchen dich") % len(data["whisparr"]["stuck"]))
    if data.get("prowlarr", {}).get("failing"):
        add("warning", "prowlarr", tr("%d indexer(s) paused after errors", "%d Indexer nach Fehlern pausiert") % len(data["prowlarr"]["failing"]))
    if "vpn" in data and not data["vpn"].get("ip"):
        add("error", "vpn", tr("VPN has no exit IP", "VPN hat keine Exit-IP"))
    for d in data.get("disks") or []:
        if d["used_percent"] >= 90:
            add("error" if d["used_percent"] >= 95 else "warning", "disks", tr("%s is %d %% full", "%s ist zu %d %% voll") % (d["path"], d["used_percent"]))
    h = data.get("host")
    if h:
        if h["age"] > HOST_STALE:
            add("warning", "host", tr("Host data is %d h old - is the timer running?", "Host-Daten sind %d h alt - läuft der Timer?") % (h["age"] // 3600))
        for p in h.get("problems") or []:
            add(p.get("level") or "warning", "host", p.get("de") if tr("en", "de") == "de" and p.get("de") else p.get("en") or "?")
    return sorted(out, key=lambda p: p["level"] != "error")
