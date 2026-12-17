"""Files in the plugin data folder (JSON, written atomically).

results.json  last search: options, stats, groups, per-image file info, handled groups
status.json   progress of a running search (written by the task, read by the UI)
ignored.json  groups the user marked "not duplicates" (kept across searches)
"""

import json
import os
import time

STALE_SECONDS = 120  # a running search updates its status at least this often


def default_data_dir(config_dir):
    base = config_dir or os.path.expanduser("~/.stash")
    return os.path.join(base, "plugin_data", "image-duplicate-checker")


def group_key(ids):
    return ",".join(str(i) for i in ids)


class Store:
    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(self.dir, exist_ok=True)

    def _path(self, name):
        return os.path.join(self.dir, name)

    def _read(self, name, default):
        try:
            with open(self._path(name), "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def _write(self, name, data):
        path = self._path(name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, separators=(",", ":"))
        os.replace(tmp, path)

    # ------------------------------------------------------------ status
    def set_status(self, **fields):
        status = dict(fields)
        status["updated"] = time.time()
        self._write("status.json", status)

    def status(self):
        st = self._read("status.json", {})
        if st.get("state") == "running" and time.time() - float(st.get("updated") or 0) > STALE_SECONDS:
            st["state"] = "stale"  # the task was stopped or crashed
        return st

    # ----------------------------------------------------------- results
    def results(self):
        return self._read("results.json", None)

    def save_results(self, results):
        self._write("results.json", results)

    def mark_done(self, keys=(), removed_ids=()):
        """Hide handled groups and forget deleted images. Returns the open group count."""
        res = self.results()
        if not res:
            return 0
        done = set(res.get("done") or [])
        done.update(keys)
        removed = set(res.get("removed") or [])
        removed.update(int(i) for i in removed_ids)
        res["done"] = sorted(done)
        res["removed"] = sorted(removed)
        self.save_results(res)
        return len(open_groups(res))

    # ----------------------------------------------------------- ignored
    def ignored(self):
        return [set(map(int, g)) for g in self._read("ignored.json", [])]

    def add_ignored(self, ids):
        groups = self._read("ignored.json", [])
        groups.append(sorted(int(i) for i in ids))
        self._write("ignored.json", groups)

    def clear_ignored(self):
        n = len(self._read("ignored.json", []))
        self._write("ignored.json", [])
        return n


def open_groups(res):
    """Groups of a result that are not handled yet, without deleted images."""
    done = set(res.get("done") or [])
    removed = set(res.get("removed") or [])
    out = []
    for ids in res.get("groups") or []:
        key = group_key(ids)
        if key in done:
            continue
        left = [i for i in ids if i not in removed]
        if len(left) > 1:
            out.append((key, left))
    return out
