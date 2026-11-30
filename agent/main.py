from __future__ import annotations

import json
import logging
import os
import signal
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from prometheus_client import Counter, Gauge, Histogram, start_http_server

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("dhm.agent")
stop_event = threading.Event()

HEARTBEATS_SENT = Counter(
    "dhm_agent_heartbeats_sent_total",
    "Heartbeats enviados com sucesso pelo agente",
    ["node_id"],
)
HEARTBEAT_FAILURES = Counter(
    "dhm_agent_heartbeat_failures_total",
    "Falhas de comunicação do agente com o monitor",
    ["node_id"],
)
HEARTBEAT_DURATION = Histogram(
    "dhm_agent_heartbeat_duration_seconds",
    "Duração da requisição de heartbeat",
    ["node_id"],
)
LAST_SUCCESS = Gauge(
    "dhm_agent_last_success_timestamp_seconds",
    "Timestamp do último heartbeat confirmado",
    ["node_id"],
)
AGENT_RUNNING = Gauge(
    "dhm_agent_running", "Indica que o processo do agente está em execução", ["node_id"]
)


def send_heartbeat(monitor_url: str, node_id: str, request_timeout: float) -> int:
    payload = json.dumps({"node_id": node_id}).encode("utf-8")
    request = Request(
        f"{monitor_url.rstrip('/')}/heartbeat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=request_timeout) as response:
        response.read()
        return response.status


def run() -> None:
    node_id = os.getenv("NODE_ID", "node-1").strip()
    monitor_url = os.getenv("MONITOR_URL", "http://localhost:8000")
    interval = float(os.getenv("HEARTBEAT_INTERVAL", "2"))
    request_timeout = float(os.getenv("REQUEST_TIMEOUT", "2"))
    metrics_port = int(os.getenv("METRICS_PORT", "9101"))
    if not node_id:
        raise ValueError("NODE_ID não pode ser vazio")
    if interval <= 0 or request_timeout <= 0:
        raise ValueError("Os intervalos devem ser maiores que zero")
    if not 1 <= metrics_port <= 65535:
        raise ValueError("METRICS_PORT deve estar entre 1 e 65535")

    start_http_server(metrics_port, addr="0.0.0.0")
    AGENT_RUNNING.labels(node_id).set(1)

    logger.info(
        "%s iniciado (monitor=%s, intervalo=%.1fs, métricas=:%d)",
        node_id,
        monitor_url,
        interval,
        metrics_port,
    )
    while not stop_event.is_set():
        cycle_started = time.monotonic()
        try:
            with HEARTBEAT_DURATION.labels(node_id).time():
                status = send_heartbeat(monitor_url, node_id, request_timeout)
            HEARTBEATS_SENT.labels(node_id).inc()
            LAST_SUCCESS.labels(node_id).set(time.time())
            logger.info("%s: heartbeat HTTP %d", node_id, status)
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            HEARTBEAT_FAILURES.labels(node_id).inc()
            logger.warning("%s: falha de comunicação: %s", node_id, exc)

        elapsed = time.monotonic() - cycle_started
        stop_event.wait(max(0.0, interval - elapsed))
    AGENT_RUNNING.labels(node_id).set(0)


def _request_stop(signum: int, _frame: object) -> None:
    logger.info("Sinal %d recebido; encerrando agente", signum)
    stop_event.set()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    run()
