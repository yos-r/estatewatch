"""Expose fault presets and check the Docker-internal control API."""

import json

import httpx

from store import SHARED

FAULT_PRESETS = json.loads((SHARED / "source-configs/toxiproxy-presets.json").read_text())


def toxiproxy_ready():
    try:
        response = httpx.get("http://toxiproxy:8474/version", timeout=0.5, trust_env=False)
        return response.status_code == 200
    except httpx.RequestError:
        return False
