from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import httpx

logger = logging.getLogger("dhm.kuma")


def parse_push_urls(
    raw_value: str, *, internal_base_url: str | None = None
) -> dict[str, str]:
    if not raw_value.strip():
        return {}
    try:
        value = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise ValueError("KUMA_PUSH_URLS deve ser um objeto JSON válido") from exc
    if not isinstance(value, dict):
        raise ValueError("KUMA_PUSH_URLS deve ser um objeto JSON")

    internal_base = urlsplit(internal_base_url) if internal_base_url else None
    if internal_base and (
        internal_base.scheme not in {"http", "https"} or not internal_base.netloc
    ):
        raise ValueError("KUMA_INTERNAL_BASE_URL deve ser uma URL HTTP válida")

    urls: dict[str, str] = {}
    for node_id, url in value.items():
        if not isinstance(node_id, str) or not isinstance(url, str):
            raise ValueError("As chaves e URLs de KUMA_PUSH_URLS devem ser strings")
        clean_url = url.strip()
        if clean_url:
            if not clean_url.startswith(("http://", "https://")):
                raise ValueError(f"URL Push inválida para {node_id}")
            push_url = urlsplit(clean_url)
            if not push_url.netloc or not push_url.path.startswith("/api/push/"):
                raise ValueError(f"URL Push inválida para {node_id}")
            # A URL copiada do Kuma vem com o host externo e parâmetros de exemplo.
            scheme = internal_base.scheme if internal_base else push_url.scheme
            netloc = internal_base.netloc if internal_base else push_url.netloc
            urls[node_id.strip()] = urlunsplit(
                (scheme, netloc, push_url.path.rstrip("/"), "", "")
            )
    return urls


@dataclass(frozen=True)
class KumaNotification:
    node_id: str
    status: str
    message: str
    ping_ms: float | None = None


class KumaNotifier:
    def __init__(
        self,
        push_urls: dict[str, str],
        *,
        timeout: float = 2.0,
        queue_size: int = 100,
    ) -> None:
        self.push_urls = push_urls.copy()
        self.timeout = timeout
        self.queue: asyncio.Queue[KumaNotification] = asyncio.Queue(queue_size)

    @property
    def configured(self) -> bool:
        return bool(self.push_urls)

    def enqueue(
        self,
        node_id: str,
        status: str,
        message: str,
        *,
        ping_ms: float | None = None,
    ) -> bool:
        if node_id not in self.push_urls:
            return False
        notification = KumaNotification(node_id, status, message, ping_ms)
        try:
            self.queue.put_nowait(notification)
            return True
        except asyncio.QueueFull:
            logger.warning("Fila do Uptime Kuma cheia; evento de %s descartado", node_id)
            return False

    async def run(self) -> None:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            while True:
                notification = await self.queue.get()
                try:
                    params: dict[str, str | float] = {
                        "status": notification.status,
                        "msg": notification.message,
                    }
                    if notification.ping_ms is not None:
                        params["ping"] = round(notification.ping_ms, 2)
                    response = await client.get(
                        self.push_urls[notification.node_id], params=params
                    )
                    response.raise_for_status()
                except (httpx.HTTPError, KeyError) as exc:
                    logger.warning(
                        "Falha ao atualizar %s no Uptime Kuma: %s",
                        notification.node_id,
                        exc,
                    )
                finally:
                    self.queue.task_done()
