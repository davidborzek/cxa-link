"""Fixtures: a fake cxa-link daemon on a local aiohttp server."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

pytest_plugins = ["pytest_homeassistant_custom_component"]

SOURCES = ["a1", "a2", "a3", "a4", "d1", "d2", "d3", "mp3", "bluetooth", "usb"]


class FakeDaemon:
    """Speaks the daemon's HTTP API: /state, /events (SSE) and /?cmd=."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "power": "off",
            "mute": "off",
            "source": "a1",
            "sources": SOURCES,
            "protocol": "1.1",
            "firmware": "05C00G01A61E",
            "model": "cxa61",
            "version": "9.9.9",
        }
        self.commands: list[dict[str, str]] = []
        # when set, every request needs "Authorization: Bearer <token>"
        self.token: str | None = None
        # what the daemon answers to a command; tests may change it
        self.reply = "OK"
        self._subscribers: list[asyncio.Queue[str | None]] = []
        self.server: TestServer | None = None

    @property
    def host(self) -> str:
        assert self.server is not None
        return self.server.host

    @property
    def port(self) -> int:
        assert self.server is not None
        return self.server.port

    def push(self, **changes: Any) -> None:
        """The amp reports a change: update the state, send it to /events."""
        self.state.update(changes)
        for queue in self._subscribers:
            queue.put_nowait(json.dumps(self.state))

    def drop_streams(self) -> None:
        """Close every open /events stream (daemon restart, network blip)."""
        for queue in self._subscribers:
            queue.put_nowait(None)

    async def handle_state(self, request: web.Request) -> web.Response:
        return web.json_response(self.state)

    async def handle_events(self, request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._subscribers.append(queue)
        try:
            await resp.write(f"data: {json.dumps(self.state)}\n\n".encode())
            while (event := await queue.get()) is not None:
                await resp.write(f"data: {event}\n\n".encode())
        finally:
            self._subscribers.remove(queue)
        return resp

    async def handle_cmd(self, request: web.Request) -> web.Response:
        self.commands.append(dict(request.query))
        return web.Response(text=self.reply)

    @web.middleware
    async def _auth(self, request: web.Request, handler):
        if (
            self.token
            and request.headers.get("Authorization") != f"Bearer {self.token}"
        ):
            return web.Response(status=401, text="unauthorized")
        return await handler(request)

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._auth])
        app.router.add_get("/state", self.handle_state)
        app.router.add_get("/events", self.handle_events)
        app.router.add_get("/", self.handle_cmd)
        return app


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


@pytest.fixture
async def daemon(socket_enabled: None) -> AsyncGenerator[FakeDaemon]:
    """A real local HTTP server: the integration's SSE client needs a socket."""
    fake = FakeDaemon()
    fake.server = TestServer(fake.app(), host="127.0.0.1")
    await fake.server.start_server()
    yield fake
    fake.drop_streams()
    await fake.server.close()
