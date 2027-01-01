"""Where the data is, which port, how to reach Stash. What the user can change lives in the database."""

import os
import re

SERVICE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_DIR = os.path.dirname(SERVICE_DIR)
MANIFEST = os.path.join(PLUGIN_DIR, "cwg.yml")
FONT_DIR = os.path.join(SERVICE_DIR, "fonts")


def read_version(path=MANIFEST):
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"^version:\s*['\"]?([^'\"\s]+)", line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return "0"


def _top_level_yaml(path):
    """The top-level "key: value" lines of Stash's config.yml, nothing else."""
    values = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"^([A-Za-z0-9_]+):\s*(.*?)\s*$", line)
                if m:
                    v = m.group(2)
                    values[m.group(1)] = v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v
    except OSError:
        pass
    return values


class Config:
    def __init__(self, env=os.environ):
        self.data_dir = env.get("CWG_DATA") or os.path.expanduser("~/.local/share/cwg")
        self.port = int(env.get("CWG_PORT") or 9994)
        self.bind = env.get("CWG_BIND") or "0.0.0.0"
        self.stash_config = env.get("CWG_STASH_CONFIG") or self._guess_stash_config()
        self.fixed_key = env.get("CWG_API_KEY") or ""
        yml = _top_level_yaml(self.stash_config) if self.stash_config else {}
        url = env.get("CWG_STASH_URL")
        if not url:
            host = yml.get("host") or "127.0.0.1"
            if host in ("0.0.0.0", "::", "[::]", ""):
                host = "127.0.0.1"
            conf_dir = os.path.dirname(self.stash_config) if self.stash_config else ""
            tls = bool(conf_dir) and all(os.path.exists(os.path.join(conf_dir, f)) for f in ("stash.crt", "stash.key"))
            url = "%s://%s:%s" % ("https" if tls else "http", host, yml.get("port") or "9999")
        self.stash_url = url.rstrip("/")
        self.api_key = self.fixed_key or yml.get("api_key") or ""
        # What the other two plugins of this list already know. Only ever read.
        self.beta_safe_db = env.get("CWG_BETA_SAFE_DB") or "/var/lib/beta-safe/beta-safe.db"
        self.tag_review = env.get("CWG_TAG_REVIEW") or "/var/lib/tag-review"
        self.store_dir = env.get("CWG_STORE") or self.data_dir          # large files: may be on another disk (setup.sh --store)
        self.model_dir = os.path.join(self.data_dir, "models")
        self.cut_dir, self.film_dir = os.path.join(self.store_dir, "cuts"), os.path.join(self.store_dir, "films")
        self.tile_path = os.path.join(self.store_dir, "tiles.db")
        self.db_path = os.path.join(self.data_dir, "cwg.db")
        for d in (self.model_dir, self.cut_dir, self.film_dir):
            os.makedirs(d, exist_ok=True)

    @staticmethod
    def _guess_stash_config():
        for c in (os.path.join(os.path.dirname(os.path.dirname(PLUGIN_DIR)), "config.yml"),
                  os.path.expanduser("~/.stash/config.yml")):
            if os.path.exists(c):
                return c
        return ""

    def reload_api_key(self):
        """The user may create or change the key while the service runs."""
        if not self.fixed_key and self.stash_config:
            self.api_key = _top_level_yaml(self.stash_config).get("api_key") or ""
