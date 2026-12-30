"""python -m tagreview [--prepare [--describe]]"""

import argparse
import logging
import sys

from aiohttp import web

from . import models
from .config import Config, read_version


def main():
    p = argparse.ArgumentParser(prog="tagreview")
    p.add_argument("--prepare", action="store_true", help="download the models and exit")
    p.add_argument("--describe", action="store_true", help="with --prepare: also the describing model (2 GB)")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s")
    cfg = Config()
    models.prepare(cfg.model_dir)
    if a.prepare:
        if a.describe:
            models.prepare_describer(cfg.model_dir, cfg.llama)
        return
    from .server import Server
    from .service import Service
    logging.getLogger("tag-review").info("version %s on %s:%d, Stash %s (API key: %s)", read_version(), cfg.bind, cfg.port, cfg.stash_url,
                                         "yes" if cfg.api_key else "no")

    async def app():
        return Server(Service(cfg)).app()
    web.run_app(app(), host=cfg.bind, port=cfg.port, print=None, access_log=None, shutdown_timeout=5)


if __name__ == "__main__":
    main()
