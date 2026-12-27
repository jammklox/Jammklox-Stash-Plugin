"""Entry point of Stack Hub (Stash raw plugin interface).

Modes:
  status       state of all services, problems first
  setup        addresses and which access data are set (never the values)
  setup_save   store address and access data of one service, then test it
"""

import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import i18n  # noqa: E402
import plog  # noqa: E402
import sources  # noqa: E402
from access import Access  # noqa: E402
from stash_api import PLUGIN_ID, Stash, StashError  # noqa: E402

VERSION = "0.1.0"


def data_dir(settings, config_dir):
    return str(settings.get("dataPath") or "").strip() or os.path.join(config_dir or ".", "plugin_data", PLUGIN_ID)


def handle(mode, args, env, folder):
    access = Access(folder)
    if mode == "status":
        result = sources.collect(access, env.get("paths") or [], os.path.join(folder, "host.json"))
        return {"version": VERSION, "sources": result, "problems": sources.problems(result)}
    if mode == "setup":
        return {"services": access.public(), "host_file": os.path.join(folder, "host.json"),
                "installer": os.path.join(os.path.dirname(os.path.abspath(__file__)), "host", "install.sh")}
    if mode == "setup_save":
        name = str(args.get("service") or "")
        access.save(name, args)
        result = sources.collect(access, [], "")[name]
        return {"services": access.public(), "test": {"state": result["state"], "error": result.get("error")}}
    raise ValueError("Unknown mode: %s" % mode)


def main():
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    args = payload.get("args") or {}
    mode = args.get("mode") or "status"
    try:
        stash = Stash(payload.get("server_connection") or {})
        try:
            env = stash.environment()
        except StashError as exc:
            plog.warning("Could not read settings: %s" % exc)
            env = {"settings": {}, "language": "", "paths": []}
        i18n.set_language(env["language"])
        output = {"output": handle(mode, args, env, data_dir(env["settings"], stash.config_dir))}
    except Exception as exc:  # noqa: BLE001 - report every error to the page
        plog.error("%s: %s" % (mode, exc))
        plog.debug(traceback.format_exc())
        output = {"error": str(exc)}
    sys.stdout.write(json.dumps(output))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
