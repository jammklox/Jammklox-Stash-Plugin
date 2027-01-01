"""python -m cwg [--prepare]"""

import argparse
import logging
import sys

from aiohttp import web

from . import models
from .config import Config, read_version


def main():
    p = argparse.ArgumentParser(prog="cwg")
    p.add_argument("--prepare", action="store_true", help="download the models, measure the speed and exit")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s")
    log, cfg = logging.getLogger("cwg"), Config()
    try:
        models.prepare(cfg.model_dir)
    except (RuntimeError, OSError) as exc:               # everything except new cutouts works without them
        log.warning("%s - new cutouts are not possible until the next start", exc)
        if a.prepare:
            raise SystemExit(1) from exc
    if a.prepare:
        from .speed import measure
        log.info("a cutout takes about %.1f seconds on this computer", measure(cfg.model_dir))
        return
    from .server import Server
    from .service import Service
    log.info("version %s on %s:%d, Stash %s (API key: %s)", read_version(), cfg.bind, cfg.port, cfg.stash_url, "yes" if cfg.api_key else "no")

    async def app():
        return Server(Service(cfg)).app()
    web.run_app(app(), host=cfg.bind, port=cfg.port, print=None, access_log=None, shutdown_timeout=5)


if __name__ == "__main__":
    main()
