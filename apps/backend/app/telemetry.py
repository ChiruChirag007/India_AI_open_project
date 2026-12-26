"""Per-chat timing counters. Never record prompts, tokens or credentials here."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import perf_counter

from langchain_core.callbacks import BaseCallbackHandler


class ChatMetrics:
    def __init__(self):
        self.lock = Lock()
        self.started = perf_counter()
        self.first_delta_ms = None
        self.active = {}
        self.tool_names = {}
        self.model_ms = []
        self.auxiliary_usage = []
        self.tools = []
        self.catalog_requests = 0
        self.catalog_ms = 0.0
        self.sql_connections = 0
        self.sql_connect_ms = 0.0

    def start(self, key):
        with self.lock:
            self.active[key] = perf_counter()

    def finish(self, key):
        with self.lock:
            start = self.active.pop(key, None)
        return (perf_counter() - start) * 1000 if start is not None else None

    def snapshot(self):
        with self.lock:
            return {
                "type": "timing",
                "total_ms": round((perf_counter() - self.started) * 1000, 1),
                "time_to_first_delta_ms": self.first_delta_ms,
                "model_calls": len(self.model_ms),
                "model_duration_ms": round(sum(self.model_ms), 1),
                "tools": list(self.tools),
                "catalog_http_requests": self.catalog_requests,
                "catalog_duration_ms": round(self.catalog_ms, 1),
                "sql_connections": self.sql_connections,
                "sql_connect_ms": round(self.sql_connect_ms, 1),
            }


_metrics: ContextVar[ChatMetrics | None] = ContextVar("chat_metrics", default=None)


def current_metrics():
    return _metrics.get()


@contextmanager
def collect_metrics():
    metrics = ChatMetrics()
    token = _metrics.set(metrics)
    try:
        yield metrics
    finally:
        _metrics.reset(token)


@contextmanager
def measure_io(kind):
    metrics = current_metrics()
    if metrics is None:
        yield
        return
    started = perf_counter()
    try:
        yield
    finally:
        elapsed = (perf_counter() - started) * 1000
        with metrics.lock:
            if kind == "catalog":
                metrics.catalog_requests += 1
                metrics.catalog_ms += elapsed
            elif kind == "connect":
                metrics.sql_connections += 1
                metrics.sql_connect_ms += elapsed


class TimingCallback(BaseCallbackHandler):
    def __init__(self, metrics):
        self.metrics = metrics

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self.metrics.start(("model", run_id))

    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        self.metrics.start(("model", run_id))

    def on_llm_end(self, response, *, run_id, **kwargs):
        elapsed = self.metrics.finish(("model", run_id))
        if elapsed is not None:
            with self.metrics.lock:
                self.metrics.model_ms.append(elapsed)

    def on_llm_error(self, error, *, run_id, **kwargs):
        self.on_llm_end(None, run_id=run_id)

    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        self.metrics.start(("tool", run_id))
        with self.metrics.lock:
            self.metrics.tool_names[run_id] = (
                kwargs.get("name") or (serialized or {}).get("name") or "unknown"
            )

    def on_tool_end(self, output, *, run_id, **kwargs):
        self._finish_tool(run_id, kwargs.get("name"), "ok")

    def on_tool_error(self, error, *, run_id, **kwargs):
        self._finish_tool(run_id, kwargs.get("name"), "error")

    def _finish_tool(self, run_id, name, status):
        elapsed = self.metrics.finish(("tool", run_id))
        with self.metrics.lock:
            recorded_name = self.metrics.tool_names.pop(run_id, None)
            if elapsed is not None:
                self.metrics.tools.append({
                    "name": name or recorded_name or "unknown", "duration_ms": round(elapsed, 1),
                    "status": status,
                })
