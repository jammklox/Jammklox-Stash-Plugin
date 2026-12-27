#!/usr/bin/env python3
"""Stack Hub host collector: writes host.json for the Stack Hub page.

Runs on the host as root (SMART and Docker need it), started by a systemd timer. Stdlib only.
Configuration: /etc/stack-hub.json, see install.sh.
"""

import glob
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request

CONFIG = "/etc/stack-hub.json"
STATE = "/var/lib/stack-hub/state.json"


def run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=dict(os.environ, LC_ALL="C")).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def problem(level, en, de):
    return {"level": level, "en": en, "de": de}


def smart():
    out = []
    try:
        scan = json.loads(run("smartctl", "--scan", "-j") or "{}").get("devices") or []
    except ValueError:
        scan = []
    for dev in scan:
        try:
            # --scan calls SATA disks "scsi", and with "-d scsi" there are no SMART values: let smartctl detect it
            kind = "auto" if dev["type"] == "scsi" else dev["type"]
            # -n standby: never wake a sleeping disk
            d = json.loads(run("smartctl", "-j", "-n", "standby", "-i", "-H", "-A", "-d", kind, dev["name"]) or "{}")
        except (ValueError, KeyError):
            continue
        if "smart_status" not in d:
            continue
        attrs = {a["id"]: a.get("raw", {}).get("value", 0) for a in (d.get("ata_smart_attributes") or {}).get("table") or []}
        nvme = d.get("nvme_smart_health_information_log") or {}
        out.append({"name": dev["name"], "model": d.get("model_name") or "", "passed": bool(d["smart_status"].get("passed")),
                    "hours": (d.get("power_on_time") or {}).get("hours"), "temp": (d.get("temperature") or {}).get("current"),
                    # reallocated, pending, uncorrectable sectors / NVMe media errors
                    "bad": sum(int(attrs.get(i, 0)) for i in (5, 197, 198)) + int(nvme.get("media_errors") or 0)})
    return out


def containers():
    out = []
    for line in run("docker", "ps", "-a", "--format", "{{json .}}").splitlines():
        try:
            c = json.loads(line)
        except ValueError:
            continue
        status = c.get("Status") or ""
        out.append({"name": c.get("Names") or "?", "status": status, "running": c.get("State") == "running",
                    "healthy": "(unhealthy)" not in status})
    return out


def newest_kernel(folder="/boot"):
    key = lambda v: [int(n) for n in re.findall(r"\d+", v)]  # noqa: E731
    versions = [os.path.basename(p)[len("vmlinuz-"):] for p in glob.glob(os.path.join(folder, "vmlinuz-*"))]
    return max(versions, key=key) if versions else ""


def newest_mtime(pattern):
    """Newest file behind a glob; a folder counts with the files directly in it."""
    newest = 0
    for path in glob.glob(pattern):
        entries = [e.path for e in os.scandir(path) if e.is_file()] if os.path.isdir(path) else [path]
        newest = max([newest] + [os.path.getmtime(e) for e in entries])
    return newest


def collect(config, now=None, boot="/boot"):
    now = now or time.time()
    data = {"time": int(now), "smart": smart(), "containers": containers(), "backups": [],
            "failed": [line.split()[0] for line in run("systemctl", "list-units", "--failed", "--plain", "--no-legend").splitlines() if line.split()],
            "kernel": platform.release(), "problems": []}
    add = data["problems"].append
    for d in data["smart"]:
        if not d["passed"]:
            add(problem("error", "%s: SMART reports a failing disk" % d["name"], "%s: SMART meldet eine defekte Platte" % d["name"]))
        elif d["bad"]:
            add(problem("warning", "%s: %d bad sectors" % (d["name"], d["bad"]), "%s: %d defekte Sektoren" % (d["name"], d["bad"])))
    ignored = set(config.get("ignore_containers") or [])
    for c in data["containers"]:
        if c["name"] in ignored:
            continue
        if not c["running"] or not c["healthy"]:
            add(problem("error", "Container %s: %s" % (c["name"], c["status"]), "Container %s: %s" % (c["name"], c["status"])))
    for b in config.get("backups") or []:
        last, days = newest_mtime(b["path"]), float(b.get("max_days") or 8)
        data["backups"].append({"name": b["name"], "time": int(last), "max_days": days})
        if not last:
            add(problem("error", "%s: no backup found" % b["name"], "%s: kein Backup gefunden" % b["name"]))
        elif now - last > days * 86400:
            age = int((now - last) / 86400)
            add(problem("warning", "%s: last backup %d days ago" % (b["name"], age), "%s: letztes Backup vor %d Tagen" % (b["name"], age)))
    for unit in data["failed"]:
        add(problem("warning", "Service %s failed" % unit, "Dienst %s ist fehlgeschlagen" % unit))
    kernel = newest_kernel(boot)
    data["reboot"] = os.path.exists("/var/run/reboot-required") or bool(kernel and kernel != data["kernel"])
    if data["reboot"]:
        add(problem("warning", "Restart needed for updates", "Neustart für Updates nötig"))
    return data


def write_as(uid, gid, path, data):
    """The target folder belongs to Stash's user, so write with that user's rights, not root's."""
    if os.geteuid() == 0:
        os.setegid(gid)
        os.seteuid(uid)
    try:
        tmp = path + ".tmp"
        if os.path.lexists(tmp):
            os.unlink(tmp)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    finally:
        if os.getuid() == 0:
            os.seteuid(0)
            os.setegid(0)


def notify(url, lang, problems, state_file=STATE):
    """Push new problems (and the all-clear) to ntfy, each only once."""
    try:
        with open(state_file, encoding="utf-8") as fh:
            before = set(json.load(fh))
    except (OSError, ValueError):
        before = set()
    current = {p[lang] for p in problems}
    # ages and uptimes change all the time: compare without the numbers
    plain = lambda texts: {re.sub(r"\d+|\(.*?\)|: (Up|Exited|Restarting).*", "", t) for t in texts}  # noqa: E731
    known = plain(before)
    fresh = [t for t in sorted(current) if not plain([t]) & known]
    text = "\n".join(fresh) if fresh else ("" if current or not before else ("Alles wieder in Ordnung" if lang == "de" else "Everything is fine again"))
    if text:
        request = urllib.request.Request(url, data=text.encode("utf-8"), headers={"Title": "Stack Hub", "Tags": "warning" if fresh else "white_check_mark"})
        with urllib.request.urlopen(request, timeout=15):
            pass
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    with open(state_file, "w", encoding="utf-8") as fh:
        json.dump(sorted(current), fh)


def main():
    with open(sys.argv[1] if len(sys.argv) > 1 else CONFIG, encoding="utf-8") as fh:
        config = json.load(fh)
    data = collect(config)
    write_as(int(config["uid"]), int(config["gid"]), config["output"], data)
    print("%d problem(s), %d container(s), %d disk(s)" % (len(data["problems"]), len(data["containers"]), len(data["smart"])))
    if config.get("ntfy"):
        try:
            notify(config["ntfy"], "de" if config.get("language") == "de" else "en", data["problems"])
        except Exception as exc:  # noqa: BLE001 - the address may be secret, print only the kind of error
            print("ntfy failed: %s" % type(exc).__name__, file=sys.stderr)


if __name__ == "__main__":
    main()
