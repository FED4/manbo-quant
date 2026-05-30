"""
data/cache.py — Simple JSON-based disk cache for API responses
"""
import json
import logging
import time
from pathlib import Path
from datetime import datetime

log = logging.getLogger("manbo-quant")

CACHE_DIR = Path.home() / ".manbo-quant" / "cache"
DEFAULT_TTL = 4 * 3600  # 4 hours


def _cache_key(prefix: str, identifier: str) -> Path:
    return CACHE_DIR / f"{prefix}_{identifier}.json"


def get(prefix: str, identifier: str, ttl: int = DEFAULT_TTL) -> dict | None:
    """Get cached data if fresh enough."""
    path = _cache_key(prefix, identifier)
    if not path.exists():
        return None

    try:
        data = json.loads(path.read_text())
        cached_at = data.get('_cached_at', 0)
        if time.time() - cached_at > ttl:
            return None
        return {k: v for k, v in data.items() if not k.startswith('_')}
    except (json.JSONDecodeError, KeyError):
        return None


def set(prefix: str, identifier: str, data: dict):
    """Store data in cache."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_key(prefix, identifier)
    data['_cached_at'] = time.time()
    data['_cached_date'] = datetime.now().isoformat()
    path.write_text(json.dumps(data, ensure_ascii=False, default=str, indent=2))


def clear(prefix: str = None):
    """Clear cache (optionally by prefix)."""
    if prefix:
        for f in CACHE_DIR.glob(f"{prefix}_*.json"):
            f.unlink()
    else:
        for f in CACHE_DIR.glob("*.json"):
            f.unlink()
