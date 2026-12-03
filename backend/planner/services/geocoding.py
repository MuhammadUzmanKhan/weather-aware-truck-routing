"""Place search via Photon (OpenStreetMap data, no API key)."""
from __future__ import annotations

import hashlib
import logging
from typing import List

import requests
from django.conf import settings
from django.core.cache import cache

CACHE_TTL_S = 24 * 3600
logger = logging.getLogger(__name__)


class GeocodingError(Exception):
    pass


def _label(props: dict) -> str:
    parts = [props.get("name"), props.get("city"), props.get("state"), props.get("countrycode")]
    seen, out = set(), []
    for part in parts:
        if part and part not in seen:
            seen.add(part)
            out.append(part)
    return ", ".join(out)


def search(query: str, limit: int = 5) -> List[dict]:
    query = query.strip()
    digest = hashlib.sha1(query.lower().encode()).hexdigest()
    key = f"geo:v1:{limit}:{digest}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    try:
        resp = requests.get(
            settings.PHOTON_URL,
            params={"q": query, "limit": limit, "lang": "en"},
            headers={"User-Agent": settings.HTTP_USER_AGENT},
            timeout=10,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        # Exception text contains the URL with the user's search query; log the type only.
        logger.warning("Geocoding request failed: %s", type(exc).__name__)
        raise GeocodingError("Place search is temporarily unavailable; please retry.") from None
    results = [
        {"label": _label(f["properties"]), "lat": f["geometry"]["coordinates"][1], "lon": f["geometry"]["coordinates"][0]}
        for f in resp.json().get("features", [])
    ]
    cache.set(key, results, CACHE_TTL_S)
    return results
