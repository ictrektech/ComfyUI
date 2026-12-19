"""Small HTTP helpers shared by gateway routes and the proxy."""
from aiohttp import web
from multidict import CIMultiDict

from . import config as cfg


def filtered(headers, excluded):
    connection = {part.lower().strip() for value in headers.getall("Connection", []) for part in value.split(",")}
    return CIMultiDict((key, value) for key, value in headers.items() if key.lower() not in excluded | connection)


def static(filename):
    async def serve(request):
        return web.FileResponse(cfg.VOS / filename, headers={"Cache-Control": "no-cache"})
    return serve


async def remote_compute_asset(request):
    root = (cfg.VOS / "remote-compute").resolve()
    path = (root / request.match_info["path"]).resolve()
    if not path.is_relative_to(root) or path.suffix != ".js" or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "no-cache"})
