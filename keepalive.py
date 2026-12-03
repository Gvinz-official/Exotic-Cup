"""Самопинг для бесплатного Render: сервис засыпает после 15 минут без входящих запросов.
Пингуем только /health, который не трогает базу, чтобы Neon спокойно засыпал."""
import asyncio
import logging
import urllib.request

log = logging.getLogger("exotic.keepalive")


def health_url(base: str | None) -> str | None:
    if not base:
        return None
    return base.rstrip("/") + "/health"


def ping(url: str, timeout: float = 15) -> int | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "exotic-cup-keepalive"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except Exception as exc:
        log.warning("keepalive: %s недоступен: %s", url, exc)
        return None


async def run(base_url: str | None, interval: int = 600) -> None:
    url = health_url(base_url)
    if not url:
        log.info("keepalive выключен: RENDER_EXTERNAL_URL не задан")
        return
    log.info("keepalive: пинг %s каждые %s с", url, interval)
    while True:
        await asyncio.sleep(interval)
        await asyncio.to_thread(ping, url)
