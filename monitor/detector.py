from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypedDict

Status = Literal["ONLINE", "SUSPECT"]


class NodeView(TypedDict):
    node_id: str
    status: Status
    age_seconds: float
    received_at: float


class EventView(TypedDict):
    node_id: str
    from_status: str
    to_status: Status
    timestamp: float


@dataclass
class _Node:
    node_id: str
    status: Status
    last_seen: float
    received_at: float


class FailureDetector:
    def __init__(
        self,
        timeout: float = 6.0,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        max_events: int = 500,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout deve ser maior que zero")
        if max_events <= 0:
            raise ValueError("max_events deve ser maior que zero")

        self.timeout = timeout
        self.clock = clock
        self.wall_clock = wall_clock
        self.max_events = max_events
        self._nodes: dict[str, _Node] = {}
        self._events: list[EventView] = []
        self._lock = threading.RLock()

    def heartbeat(self, node_id: str) -> NodeView:
        clean_id = node_id.strip()
        if not clean_id:
            raise ValueError("node_id não pode ser vazio")

        with self._lock:
            now = self.clock()
            received_at = self.wall_clock()
            node = self._nodes.get(clean_id)
            if node is None:
                node = _Node(clean_id, "ONLINE", now, received_at)
                self._nodes[clean_id] = node
                self._record_event(clean_id, "UNKNOWN", "ONLINE", received_at)
            else:
                previous = node.status
                node.last_seen = now
                node.received_at = received_at
                node.status = "ONLINE"
                if previous != "ONLINE":
                    self._record_event(clean_id, previous, "ONLINE", received_at)
            return self._node_view(node, now)

    def scan(self) -> list[str]:
        transitioned: list[str] = []
        with self._lock:
            now = self.clock()
            event_time = self.wall_clock()
            for node in self._nodes.values():
                if node.status == "ONLINE" and now - node.last_seen >= self.timeout:
                    node.status = "SUSPECT"
                    transitioned.append(node.node_id)
                    self._record_event(node.node_id, "ONLINE", "SUSPECT", event_time)
        return transitioned

    def nodes(self) -> list[NodeView]:
        with self._lock:
            now = self.clock()
            return [
                self._node_view(node, now)
                for node in sorted(self._nodes.values(), key=lambda item: item.node_id)
            ]

    def events(self) -> list[EventView]:
        with self._lock:
            return [event.copy() for event in reversed(self._events)]

    def _node_view(self, node: _Node, now: float) -> NodeView:
        return {
            "node_id": node.node_id,
            "status": node.status,
            "age_seconds": round(max(0.0, now - node.last_seen), 2),
            "received_at": node.received_at,
        }

    def _record_event(
        self, node_id: str, from_status: str, to_status: Status, timestamp: float
    ) -> None:
        self._events.append(
            {
                "node_id": node_id,
                "from_status": from_status,
                "to_status": to_status,
                "timestamp": timestamp,
            }
        )
        if len(self._events) > self.max_events:
            del self._events[: len(self._events) - self.max_events]
