from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from aiohttp import web


def utc_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class HealthState:
    ready: bool = False
    bot_username: str = ""
    environment: str = "local"
    phase: str = "booting"
    last_error: str = ""
    started_at: str = field(default_factory=utc_iso)

    def set_phase(self, phase: str) -> None:
        self.phase = phase
        self.last_error = ""

    def set_error(self, exc: BaseException) -> None:
        self.ready = False
        self.phase = "error"
        self.last_error = f"{type(exc).__name__}: {exc}"[:500]

    def payload(self) -> dict[str, object]:
        return {
            "status": "ready" if self.ready else self.phase,
            "ready": self.ready,
            "bot": self.bot_username,
            "environment": self.environment,
            "started_at": self.started_at,
            "error": self.last_error or None,
        }


async def start_health_server(port: int, state: HealthState) -> web.AppRunner:
    async def health(_: web.Request) -> web.Response:
        # Railway's liveness healthcheck must only verify that the process and
        # HTTP server are alive. External dependencies are reported by /ready.
        return web.json_response(state.payload(), status=200)

    async def ready(_: web.Request) -> web.Response:
        return web.json_response(state.payload(), status=200 if state.ready else 503)

    async def root(_: web.Request) -> web.Response:
        return web.json_response(
            {
                "service": "telegram-vpn-shop-bot",
                **state.payload(),
                "health": "/health",
                "readiness": "/ready",
            },
            status=200,
        )

    app = web.Application()
    app.router.add_get("/", root)
    app.router.add_get("/health", health)
    app.router.add_get("/ready", ready)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    return runner
