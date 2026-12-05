"""Run the Steam and HUD API on the bot's event loop."""
import asyncio
import logging
import os
import socket
from contextlib import contextmanager

import uvicorn

from .steam_web import app

log = logging.getLogger(__name__)


class BotOwnedServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        # Discord and the process runner own shutdown.
        yield


class IsleWebService:
    def __init__(self):
        self.server = None
        self.task = None

    def start(self):
        if self.task is not None or not os.getenv("ISLE_LINK_CALLBACK", "").strip():
            return

        try:
            port = int(os.getenv("ISLE_API_PORT", "8766"))
            if not 1 <= port <= 65535:
                raise ValueError("ISLE_API_PORT must be between 1 and 65535")
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                # Rebind after a restart while closed connections are in TIME_WAIT.
                # A second active listener still fails to bind.
                if os.name == "posix":
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(("127.0.0.1", port))
                listener.setblocking(False)
            except BaseException:
                listener.close()
                raise
        except (OSError, ValueError):
            log.exception("Steam/HUD API could not bind to loopback. Check ISLE_API_PORT and stop any standalone callback server.")
            return

        config = uvicorn.Config(
            app, host="127.0.0.1", port=port, access_log=False,
            log_config=None, proxy_headers=False, lifespan="on",
            timeout_graceful_shutdown=10,
        )
        self.server = BotOwnedServer(config)
        self.task = asyncio.create_task(self._serve(listener), name="isle-steam-hud-api")

    async def _serve(self, listener):
        with listener:
            if self.server.should_exit:
                return
            try:
                await self.server.serve(sockets=[listener])
            except (Exception, SystemExit):
                log.exception("Steam/HUD API stopped unexpectedly")
            else:
                if not self.server.should_exit:
                    log.error("Steam/HUD API stopped. Check the API startup and database logs.")

    async def close(self):
        if self.task is not None:
            self.server.should_exit = True
            await self.task
            self.task = None
            self.server = None
