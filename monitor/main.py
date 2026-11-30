from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from prometheus_client import Counter, Gauge, make_asgi_app
from pydantic import BaseModel, Field

from monitor.detector import EventView, FailureDetector, NodeView
from monitor.kuma import KumaNotifier, parse_push_urls

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("dhm.monitor")

TIMEOUT_SECONDS = float(os.getenv("TIMEOUT_SECONDS", "6"))
SCAN_INTERVAL_SECONDS = float(os.getenv("SCAN_INTERVAL_SECONDS", "1"))
KUMA_PUBLIC_URL = os.getenv("KUMA_PUBLIC_URL", "http://localhost:3001")
if SCAN_INTERVAL_SECONDS <= 0:
    raise ValueError("SCAN_INTERVAL_SECONDS deve ser maior que zero")

detector = FailureDetector(timeout=TIMEOUT_SECONDS)
kuma_notifier = KumaNotifier(
    parse_push_urls(
        os.getenv("KUMA_PUSH_URLS", ""),
        internal_base_url=os.getenv("KUMA_INTERNAL_BASE_URL") or None,
    )
)
STATIC_DIR = Path(__file__).resolve().parent / "static"

HEARTBEATS_TOTAL = Counter(
    "dhm_heartbeats_total", "Heartbeats aceitos pelo monitor", ["node_id"]
)
STATE_TRANSITIONS_TOTAL = Counter(
    "dhm_state_transitions_total",
    "Transições de estado dos nós",
    ["node_id", "from_status", "to_status"],
)
NODE_ONLINE = Gauge(
    "dhm_node_online", "Estado do nó: 1 para ONLINE e 0 para SUSPECT", ["node_id"]
)
HEARTBEAT_AGE = Gauge(
    "dhm_heartbeat_age_seconds", "Idade do último heartbeat", ["node_id"]
)
KUMA_NOTIFICATIONS_TOTAL = Counter(
    "dhm_kuma_notifications_total",
    "Atualizações enfileiradas para o Uptime Kuma",
    ["node_id", "status"],
)


class HeartbeatRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")


class HeartbeatResponse(BaseModel):
    accepted: bool = True
    node: NodeView


async def detector_loop() -> None:
    while True:
        await asyncio.sleep(SCAN_INTERVAL_SECONDS)
        transitioned = detector.scan()
        for node in detector.nodes():
            NODE_ONLINE.labels(node["node_id"]).set(node["status"] == "ONLINE")
            HEARTBEAT_AGE.labels(node["node_id"]).set(node["age_seconds"])
        for node_id in transitioned:
            logger.warning("Nó %s passou para SUSPECT", node_id)
            STATE_TRANSITIONS_TOTAL.labels(node_id, "ONLINE", "SUSPECT").inc()
            if kuma_notifier.enqueue(
                node_id,
                "down",
                f"Timeout: nenhum heartbeat por {TIMEOUT_SECONDS:g} segundos",
            ):
                KUMA_NOTIFICATIONS_TOTAL.labels(node_id, "down").inc()


@asynccontextmanager
async def lifespan(_: FastAPI):
    tasks = [asyncio.create_task(detector_loop(), name="failure-detector")]
    if kuma_notifier.configured:
        tasks.append(asyncio.create_task(kuma_notifier.run(), name="kuma-notifier"))
    logger.info(
        "Monitor iniciado (timeout=%.1fs, scan=%.1fs, kuma=%s)",
        TIMEOUT_SECONDS,
        SCAN_INTERVAL_SECONDS,
        "configurado" if kuma_notifier.configured else "aguardando configuração",
    )
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(
    title="Distributed Heartbeat Monitor",
    version="0.1.0",
    description="Monitor de nós distribuídos baseado em heartbeats e timeouts.",
    lifespan=lifespan,
)
app.mount("/metrics", make_asgi_app())


@app.post("/heartbeat", response_model=HeartbeatResponse)
async def heartbeat(payload: HeartbeatRequest) -> HeartbeatResponse:
    previous_status = next(
        (
            node["status"]
            for node in detector.nodes()
            if node["node_id"] == payload.node_id
        ),
        "UNKNOWN",
    )
    node = detector.heartbeat(payload.node_id)
    HEARTBEATS_TOTAL.labels(payload.node_id).inc()
    NODE_ONLINE.labels(payload.node_id).set(1)
    HEARTBEAT_AGE.labels(payload.node_id).set(0)
    if previous_status != "ONLINE":
        STATE_TRANSITIONS_TOTAL.labels(
            payload.node_id, previous_status, "ONLINE"
        ).inc()
    if kuma_notifier.enqueue(
        payload.node_id, "up", "Heartbeat recebido pelo monitor DHM"
    ):
        KUMA_NOTIFICATIONS_TOTAL.labels(payload.node_id, "up").inc()
    logger.info("Heartbeat recebido de %s", payload.node_id)
    return HeartbeatResponse(node=node)


@app.get("/nodes", response_model=list[NodeView])
async def list_nodes() -> list[NodeView]:
    return detector.nodes()


@app.get("/nodes/{node_id}/health")
async def node_health(node_id: str) -> JSONResponse:
    node = next(
        (item for item in detector.nodes() if item["node_id"] == node_id), None
    )
    if node is None:
        return JSONResponse(
            status_code=404,
            content={"node_id": node_id, "status": "UNKNOWN"},
        )
    status_code = 200 if node["status"] == "ONLINE" else 503
    return JSONResponse(status_code=status_code, content=node)


@app.get("/events", response_model=list[EventView])
async def list_events() -> list[EventView]:
    return detector.events()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def official_dashboard() -> RedirectResponse:
    return RedirectResponse(KUMA_PUBLIC_URL)


@app.get("/legacy-dashboard", include_in_schema=False)
async def legacy_dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
