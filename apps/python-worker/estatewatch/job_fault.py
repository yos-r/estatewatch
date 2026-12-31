"""Wrap a selected pool route in a temporary Toxiproxy listener."""

import json
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx

from estatewatch.config import SHARED
from estatewatch.reliability import proxy_config

PRESETS = json.loads((SHARED / "source-configs/toxiproxy-presets.json").read_text())


@contextmanager
def job_fault(proxy, proxy_id, context, logger):
    # The queue holds the source lock for the entire attempt.
    name = f"estatewatch-job-{context['source_code']}"
    path = f"/proxies/{name}"
    upstream = urlsplit(proxy).netloc.rsplit("@", 1)[-1]
    preset = PRESETS[context["proxy_fault"]]
    with httpx.Client(base_url="http://toxiproxy:8474", timeout=2, trust_env=False) as api:
        def remove():
            response = api.delete(path)
            if response.status_code != 404:
                response.raise_for_status()

        try:
            route = None
            try:
                remove()
                created = api.post("/proxies", json={
                    "name": name, "listen": "0.0.0.0:0", "upstream": upstream, "enabled": True,
                }).raise_for_status().json()
                port = int(created["listen"].rsplit(":", 1)[1])
                api.post(f"{path}/toxics", json={
                    "name": "manual-job", "type": preset["type"], "stream": "downstream",
                    "toxicity": 1, "attributes": preset["attributes"],
                }).raise_for_status()
                route, _ = proxy_config(f"http://toxiproxy:{port}", proxy_id)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError):
                logger.warning("toxiproxy_setup_failed", extra={"event_context": context})
            yield route
        finally:
            try:
                remove()
            except httpx.HTTPError:
                logger.warning("toxiproxy_cleanup_failed", extra={"event_context": context})
