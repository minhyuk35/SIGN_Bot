"""
Entry point for Render deployment.
Starts the aiohttp health server on $PORT alongside the Discord bot.
"""
import asyncio
import os
import resource
from pathlib import Path

from aiohttp import web

BASE_DIR = Path(__file__).resolve().parent
HEALTH_HTML = BASE_DIR / "health.html"
RENDER_FREE_PLAN_LIMIT_MB = 512


async def handle_health(request: web.Request) -> web.Response:
    return web.Response(
        text=HEALTH_HTML.read_text(encoding="utf-8"),
        content_type="text/html",
        charset="utf-8",
    )


def _current_rss_mb() -> float | None:
    """Linux 전용: /proc/self/status 의 VmRSS(현재 실제 사용 중인 메모리)를 MB로 반환."""
    try:
        with open("/proc/self/status", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except (FileNotFoundError, ValueError, IndexError):
        return None
    return None


async def handle_memory(request: web.Request) -> web.Response:
    """Render 무료 플랜은 대시보드 메모리 그래프가 막혀 있어, 직접 확인용으로 노출."""
    current_mb = _current_rss_mb()
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    return web.json_response({
        "current_rss_mb": round(current_mb, 1) if current_mb is not None else None,
        "peak_rss_mb": round(peak_mb, 1),
        "render_free_plan_limit_mb": RENDER_FREE_PLAN_LIMIT_MB,
    })


async def main() -> None:
    # ── Health server ──────────────────────────────────────────────────
    port = int(os.environ.get("PORT", 8080))
    app = web.Application()
    app.router.add_get("/",       handle_health)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/mem",    handle_memory)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"[health] Listening on port {port}", flush=True)

    # ── Discord bot (메인 + 마피아 AI 플레이어들, 같은 프로세스에서 동시 실행) ─────
    from bot import main as bot_main  # noqa: PLC0415 — imported here to share event loop
    from ai_players import run_ai_players  # noqa: PLC0415
    await asyncio.gather(bot_main(), run_ai_players())


if __name__ == "__main__":
    asyncio.run(main())
