"""Prometheus metrics and the per-request hooks that record them (and the request log).

Technical metrics are updated on every request. Business metrics are read
from SQLite at scrape time by a custom Collector, so they are always correct
and survive app restarts.
"""
import logging
import time

from flask import g, request
from prometheus_client import REGISTRY, Counter, Gauge, Histogram
from prometheus_client.core import GaugeMetricFamily

from app.db import connect
from app.logging_config import LOGGER_NAME

log = logging.getLogger(LOGGER_NAME)

# --- Technical metrics ---------------------------------------------------------
REQUESTS = Counter("http_requests_total", "HTTP requests handled",
                   ["method", "endpoint", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Time spent handling a request",
                    ["endpoint"])
APP_INFO = Gauge("app_info", "Always 1; labels carry version and student info",
                 ["version", "student_info"])


# --- Business metrics (queried from SQLite when Prometheus scrapes) -----------
class LostFoundCollector:
    def __init__(self):
        self.db_path = None          # set by create_app()

    def collect(self):
        if self.db_path is None:
            return
        items = GaugeMetricFamily("lostfound_items", "Number of reports",
                                  labels=["type", "status", "category"])
        matches = GaugeMetricFamily("lostfound_matches", "Number of matches",
                                    labels=["status"])
        try:
            conn = connect(self.db_path)
            try:
                for row in conn.execute("SELECT type, status, category, COUNT(*) AS n FROM items"
                                        " GROUP BY type, status, category"):
                    items.add_metric([row["type"], row["status"], row["category"]], row["n"])
                for row in conn.execute("SELECT status, COUNT(*) AS n FROM matches GROUP BY status"):
                    matches.add_metric([row["status"]], row["n"])
            finally:
                conn.close()
        except Exception:
            log.error("Could not read business metrics from database", exc_info=True)
        yield items
        yield matches


COLLECTOR = LostFoundCollector()
REGISTRY.register(COLLECTOR)       # registered once, when this module is first imported


def endpoint_label():
    """Route TEMPLATE (e.g. /api/items/<int:item_id>/matches), never the raw path,
    so /api/items/1 and /api/items/2 are counted together (low label cardinality)."""
    return request.url_rule.rule if request.url_rule else "unknown"


def init_metrics(app, version, student_info):
    COLLECTOR.db_path = app.config["DB_PATH"]
    APP_INFO.labels(version=version, student_info=student_info).set(1)

    @app.before_request
    def start_timer():
        g.start_time = time.perf_counter()

    @app.after_request
    def record_request(response):
        if request.path == "/metrics":           # don't measure Prometheus itself
            return response
        duration = time.perf_counter() - g.get("start_time", time.perf_counter())
        endpoint = endpoint_label()
        REQUESTS.labels(request.method, endpoint, str(response.status_code)).inc()
        LATENCY.labels(endpoint).observe(duration)
        if request.path != "/health":            # health checks every few seconds would flood the logs
            log.info("Request handled", extra={"fields": {
                "method": request.method, "endpoint": endpoint,
                "status": response.status_code, "duration_ms": round(duration * 1000, 1)}})
        return response
