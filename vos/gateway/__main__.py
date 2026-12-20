import logging

from aiohttp import web

from .app import app

logging.basicConfig(level=logging.INFO)
web.run_app(app(), port=8188, access_log=None)
