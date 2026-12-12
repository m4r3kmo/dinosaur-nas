import json
import math
import os
import logging
import threading
import time

from urllib.parse import urlencode
from urllib.request import urlopen

from fastshare import FastShareClient
from providers.webshare import WebShareProvider

logger = logging.getLogger(__name__)

PROMETHEUS_URL = os.getenv(
    "PROMETHEUS_URL",
    "http://dinosaur-monitoring-prometheus.monitoring.svc.cluster.local:9090",
).rstrip("/")

WEBSHARE_VIP_CACHE_TTL = 3600
WEBSHARE_VIP_ERROR_TTL = 300
_webshare_vip_lock = threading.Lock()
_webshare_vip_cache = {
    "expires": 0.0,
    "value": None,
}

FASTSHARE_VIP_CACHE_TTL = 3600
FASTSHARE_VIP_ERROR_TTL = 300
_fastshare_vip_lock = threading.Lock()
_fastshare_vip_cache = {
    "expires": 0.0,
    "value": None,
}

QUERIES = {
    "cpu_temp": (
        'node_hwmon_temp_celsius'
        '{chip="platform_coretemp_0",sensor="temp1"}'
    ),
    "gpu_temp": "dinosaur_gpu_temperature_celsius",
    "ram_usage": (
        '100 * (1 - '
        'node_memory_MemAvailable_bytes{job="node-exporter"} / '
        'node_memory_MemTotal_bytes{job="node-exporter"})'
    ),
}


def read_metric(query: str) -> float | None:
    url = (
        f"{PROMETHEUS_URL}/api/v1/query?"
        + urlencode({"query": query})
    )

    try:
        with urlopen(url, timeout=2) as response:
            payload = json.load(response)

        if payload.get("status") != "success":
            return None

        results = payload["data"]["result"]

        values = [
            float(result["value"][1])
            for result in results
        ]

        values = [
            value for value in values
            if math.isfinite(value)
        ]

        return round(max(values), 1) if values else None

    except Exception as exc:
        logger.debug("Prometheus query failed: %s", exc)
        return None


def get_webshare_vip_status() -> dict | None:
    username = os.getenv("WEBSHARE_USERNAME")
    password = os.getenv("WEBSHARE_PASSWORD")

    if not username or not password:
        return None

    now = time.monotonic()

    with _webshare_vip_lock:
        if now < _webshare_vip_cache["expires"]:
            return _webshare_vip_cache["value"]

    try:
        client = WebShareProvider()
        client.login(username, password)
        status = client.account_status()
        ttl = WEBSHARE_VIP_CACHE_TTL
    except Exception as exc:
        logger.debug("Webshare VIP status check failed: %s", exc)
        status = None
        ttl = WEBSHARE_VIP_ERROR_TTL

    with _webshare_vip_lock:
        _webshare_vip_cache["value"] = status
        _webshare_vip_cache["expires"] = time.monotonic() + ttl

    return status


def get_fastshare_vip_status() -> dict | None:
    username = os.getenv("FASTSHARE_USERNAME")
    password = os.getenv("FASTSHARE_PASSWORD")

    if not username or not password:
        return None

    now = time.monotonic()

    with _fastshare_vip_lock:
        if now < _fastshare_vip_cache["expires"]:
            return _fastshare_vip_cache["value"]

    try:
        client = FastShareClient()
        client.login(username, password)
        status = client.account_status()
        ttl = FASTSHARE_VIP_CACHE_TTL
    except Exception as exc:
        logger.debug("FastShare VIP status check failed: %s", exc)
        status = None
        ttl = FASTSHARE_VIP_ERROR_TTL

    with _fastshare_vip_lock:
        _fastshare_vip_cache["value"] = status
        _fastshare_vip_cache["expires"] = time.monotonic() + ttl

    return status


def get_system_metrics() -> dict:
    metrics = {
        name: read_metric(query)
        for name, query in QUERIES.items()
    }
    metrics["webshare_vip"] = get_webshare_vip_status()
    metrics["fastshare_vip"] = get_fastshare_vip_status()
    return metrics
