"""Stack Hub: sources against fake services, access data, host collector."""

import importlib.util
import json
import os
import stat
import subprocess
import sys
import threading
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "..", "plugins", "stack-hub")
sys.path[:0] = [PLUGIN, HERE]
# other plugins have modules with the same names
for name in ("i18n", "plog", "stash_api", "main"):
    sys.modules.pop(name, None)

import access  # noqa: E402
import fake_stack  # noqa: E402
import main  # noqa: E402
import sources  # noqa: E402

spec = importlib.util.spec_from_file_location("collector", os.path.join(PLUGIN, "host", "collector.py"))
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


@pytest.fixture(scope="module")
def url():
    server = fake_stack.serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % server.server_port
    server.shutdown()


def configured(tmp_path, url):
    a = access.Access(str(tmp_path))
    a.save("qbittorrent", {"enabled": True, "url": url, "username": "u", "password": fake_stack.PASSWORD})
    for name in ("whisparr", "prowlarr", "vpn"):
        a.save(name, {"enabled": True, "url": url, "api_key": fake_stack.KEY})
    return a


def test_all_sources_and_problems(tmp_path, url):
    configured(tmp_path, url)
    out = main.handle("status", {}, {"paths": [str(tmp_path)]}, str(tmp_path))
    src = out["sources"]
    assert {n: s["state"] for n, s in src.items()} == {"qbittorrent": "ok", "whisparr": "ok", "prowlarr": "ok", "vpn": "ok", "disks": "ok", "host": "off"}
    q = src["qbittorrent"]["data"]
    assert [t["name"] for t in q["active"]] == ["loading fast", "stalled since now"]
    assert len(q["problems"]) == 2 and q["total"] == 5
    assert src["whisparr"]["data"]["stuck"] == [{"name": "needs help", "reason": "No files found are eligible for import"}]
    assert len(src["whisparr"]["data"]["health"]) == 1
    assert [f["name"] for f in src["prowlarr"]["data"]["failing"]] == ["One"]
    assert {p["source"] for p in out["problems"]} >= {"qbittorrent", "whisparr", "prowlarr"}
    # nothing secret in anything the browser gets
    text = json.dumps([out, main.handle("setup", {}, {}, str(tmp_path))])
    for secret in (fake_stack.KEY, fake_stack.PASSWORD, "SECRET-COOKIE"):
        assert secret not in text


def test_access_file(tmp_path, url):
    a = configured(tmp_path, url)
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(a.path).st_mode) == 0o600
    a.save("vpn", {"enabled": True, "url": url})                      # empty = keep
    assert access.Access(str(tmp_path)).get("vpn")["api_key"] == fake_stack.KEY
    a.save("vpn", {"enabled": True, "url": "http://evil.example"})    # new address = key is dropped
    assert "api_key" not in a.get("vpn")
    a.save("vpn", {"enabled": False})
    assert a.get("vpn") is None
    for bad in ("file:///etc/passwd", "http://user:pw@host", "ftp://x"):
        with pytest.raises(ValueError):
            a.save("vpn", {"enabled": True, "url": bad})
    with pytest.raises(ValueError):
        a.save("vpn", {"enabled": True, "api_key": "a\r\nX: y"})


def test_wrong_password_is_tried_once(tmp_path, url):
    a = access.Access(str(tmp_path))
    fake_stack.LOGINS.clear()
    form = {"service": "qbittorrent", "enabled": True, "url": url, "username": "u", "password": "wrong"}
    assert main.handle("setup_save", form, {}, str(tmp_path))["test"]["state"] == "error"
    for _ in range(3):
        assert main.handle("status", {}, {}, str(tmp_path))["sources"]["qbittorrent"]["state"] == "error"
    assert fake_stack.LOGINS == [False]
    form["password"] = fake_stack.PASSWORD
    assert main.handle("setup_save", form, {}, str(tmp_path))["test"]["state"] == "ok"


def test_saving_at_the_same_time(tmp_path):
    jobs = []
    for name in access.SERVICES:
        args = {"mode": "setup_save", "service": name, "enabled": True, "url": "http://127.0.0.1:9", "api_key": "k", "password": "p"}
        payload = {"server_connection": {"Host": "127.0.0.1", "Port": 9, "Dir": str(tmp_path)}, "args": args}
        p = subprocess.Popen([sys.executable, os.path.join(PLUGIN, "main.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        p.stdin.write(json.dumps(payload).encode())
        jobs.append(p)
    for p in jobs:
        p.stdin.close()
    for p in jobs:
        p.wait(30)
    saved = access.Access(str(tmp_path / "plugin_data" / "stack-hub"))
    assert all(saved.get(name) for name in access.SERVICES)


def test_broken_services(tmp_path, url):
    a = configured(tmp_path, url)
    a.save("whisparr", {"enabled": True, "url": "http://127.0.0.1:9", "api_key": "k"})
    a.save("prowlarr", {"enabled": True, "url": url, "api_key": "wrong-key"})
    a.save("vpn", {"enabled": True, "url": url + "/redirect", "api_key": fake_stack.KEY})
    out = main.handle("status", {}, {}, str(tmp_path))
    assert [out["sources"][n]["state"] for n in ("qbittorrent", "whisparr", "prowlarr", "vpn")] == ["ok", "error", "error", "error"]
    assert "wrong-key" not in json.dumps(out)
    assert out["sources"]["vpn"]["error"] == "HTTP 302"


def test_host_file(tmp_path):
    f = tmp_path / "host.json"
    f.write_text(json.dumps({"time": time.time() - 7300, "problems": [{"level": "error", "en": "x", "de": "y"}]}))
    probs = main.handle("status", {}, {}, str(tmp_path))["problems"]
    assert [p["text"] for p in probs] == ["x", "Host data is 2 h old - is the timer running?"]


def test_collector(tmp_path, monkeypatch):
    now = time.time()
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "old.sqlite").write_text("x")
    os.utime(tmp_path / "db" / "old.sqlite", (now - 20 * 86400,) * 2)
    boot = tmp_path / "boot"
    boot.mkdir()
    for v in ("6.12.9-a", "6.12.117-a", "6.12.122-a"):
        (boot / ("vmlinuz-" + v)).write_text("")
    assert collector.newest_kernel(str(boot)) == "6.12.122-a"
    answers = {
        "docker": '{"Names":"good","Status":"Up 2 days (healthy)","State":"running"}\n{"Names":"sick","Status":"Up 1 hour (unhealthy)","State":"running"}\n'
                  '{"Names":"ignored","Status":"Exited (0)","State":"exited"}\n',
        "systemctl": "foo.service loaded failed failed Foo\n",
    }

    def run(*cmd):
        if cmd[0] == "smartctl":
            if "--scan" in cmd:
                return json.dumps({"devices": [{"name": "/dev/sda", "type": "scsi"}, {"name": "/dev/sdb", "type": "sat"}]})
            assert cmd[-3:-1] != ("-d", "scsi")  # what smartctl --scan says about SATA disks
            if cmd[-1] == "/dev/sdb":
                return json.dumps({"power_mode": "STANDBY"})
            return json.dumps({"smart_status": {"passed": True}, "power_on_time": {"hours": 5}, "temperature": {"current": 30},
                               "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}, {"id": 197, "raw": {"value": 3}}]}})
        return answers[cmd[0]]
    monkeypatch.setattr(collector, "run", run)
    data = collector.collect({"backups": [{"name": "DB", "path": str(tmp_path / "db"), "max_days": 8}, {"name": "None", "path": str(tmp_path / "no*")}],
                              "ignore_containers": ["ignored"]}, now=now, boot=str(boot))
    text = [p["en"] for p in data["problems"]]
    assert text == ["/dev/sda: 3 bad sectors", "Container sick: Up 1 hour (unhealthy)", "DB: last backup 20 days ago", "None: no backup found",
                    "Service foo.service failed", "Restart needed for updates"]
    out = tmp_path / "host.json"
    collector.write_as(os.getuid(), os.getgid(), str(out), data)
    assert json.loads(out.read_text())["reboot"] is True


def test_ntfy_only_news(tmp_path, monkeypatch):
    sent = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass
    monkeypatch.setattr(collector.urllib.request, "urlopen", lambda r, timeout: sent.append(r.data.decode()) or Answer())
    state = str(tmp_path / "s" / "state.json")
    old = {"en": "DB: last backup 9 days ago"}
    collector.notify("http://x/t", "en", [old], state)
    collector.notify("http://x/t", "en", [{"en": "DB: last backup 10 days ago"}], state)
    collector.notify("http://x/t", "en", [{"en": "DB: last backup 10 days ago"}, {"en": "Restart needed for updates"}], state)
    collector.notify("http://x/t", "en", [], state)
    collector.notify("http://x/t", "en", [], state)
    assert sent == ["DB: last backup 9 days ago", "Restart needed for updates", "Everything is fine again"]


def test_main_protocol(tmp_path):
    payload = {"server_connection": {"Host": "127.0.0.1", "Port": 9, "Dir": str(tmp_path)}, "args": {"mode": "setup"}}
    r = subprocess.run([sys.executable, os.path.join(PLUGIN, "main.py")], input=json.dumps(payload), capture_output=True, text=True, timeout=30)
    out = json.loads(r.stdout)["output"]
    assert out["services"]["whisparr"] == {"enabled": False, "url": "http://localhost:6969", "set": {"api_key": False}}
